import io
import json
import os
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import HTTPError

import cloudsync
from server import Handler

TOKEN = 'vercel_blob_rw_TestStore_not-a-real-token'
EMPTY = {'version': 1, 'jobs': [], 'dismissedFeedKeys': [], 'sync': {'version': 1, 'clocks': {}, 'deleted': {}}}


class Response(io.BytesIO):
    headers = {'ETag': 'revision-one'}


class CloudTest(unittest.TestCase):
    def test_shared_feed_identity_tombstones_accept_bounded_urls_and_roles_only(self):
        state=json.loads(json.dumps(EMPTY))
        state['sync']['deleted']={'role:companhia|analista de dados':[100,'phone'],'url:https://example.com/'+('a'*300):[100,'phone']}
        cloudsync.validate_state(state)
        state['sync']['deleted']['x'*101]=[100,'phone']
        with self.assertRaises(ValueError):cloudsync.validate_state(state)

    def test_unconfigured_does_not_make_network_requests(self):
        with patch.dict(os.environ, {'BLOB_READ_WRITE_TOKEN': ''}), patch('cloudsync.open_blob') as upstream:
            self.assertEqual(cloudsync.read_state(), {'configured': False})
            self.assertEqual(cloudsync.write_state({}), {'configured': False})
            upstream.assert_not_called()

    def test_private_origin_read_bypasses_cache_and_never_accepts_user_urls(self):
        with patch.dict(os.environ, {'BLOB_READ_WRITE_TOKEN': TOKEN}), patch('cloudsync.open_blob', return_value=Response(json.dumps(EMPTY).encode())) as upstream:
            self.assertEqual(cloudsync.read_state()['revision'], 'revision-one')
            request = upstream.call_args.args[0]
            self.assertEqual(request.full_url, 'https://teststore.private.blob.vercel-storage.com/proximo-passo/state-v1.json?cache=0')
            self.assertEqual(request.get_header('Authorization'), 'Bearer ' + TOKEN)

    def test_cas_required_and_atomic_create_never_blindly_overwrites(self):
        for revision in (None, 'known-etag'):
            with patch.dict(os.environ, {'BLOB_READ_WRITE_TOKEN': TOKEN}), patch('cloudsync.open_blob', return_value=Response(b'{"etag":"new-etag"}')) as upstream:
                cloudsync.write_state({'revision': revision, 'state': EMPTY})
                request = upstream.call_args.args[0]
                self.assertEqual(request.method, 'PUT')
                self.assertEqual(request.get_header('X-vercel-blob-access'), 'private')
                self.assertEqual(request.get_header('X-add-random-suffix'), '0')
                self.assertEqual(request.get_header('X-allow-overwrite'), '1' if revision else '0')
                self.assertEqual(request.get_header('X-if-match'), revision)
        with patch.dict(os.environ, {'BLOB_READ_WRITE_TOKEN': TOKEN}):
            for payload in ({'state': EMPTY}, {'state': EMPTY, 'revision': 'x\r\nInjected:y'}, {'state': {}, 'revision': None}):
                with self.assertRaises(ValueError):cloudsync.write_state(payload)

    def test_conflicts_and_missing_blob_are_distinct_from_provider_failure(self):
        for code, details in [(412,b''),(409,b''),(400,b'{"error":{"code":"blob_already_exists"}}')]:
            with patch.dict(os.environ, {'BLOB_READ_WRITE_TOKEN': TOKEN}), patch('cloudsync.open_blob', side_effect=HTTPError('test',code,'test',{},io.BytesIO(details))):
                with self.assertRaises(cloudsync.Conflict):cloudsync.write_state({'state':EMPTY,'revision':None})
        for code in (404,403,500):
            with patch.dict(os.environ, {'BLOB_READ_WRITE_TOKEN': TOKEN}), patch('cloudsync.open_blob', side_effect=HTTPError('test',code,'test',{},io.BytesIO())):
                if code==404:self.assertIsNone(cloudsync.read_state()['state'])
                else:
                    with self.assertRaises(HTTPError):cloudsync.read_state()

    def test_invalid_remote_and_oversized_response_fail_closed(self):
        with patch.dict(os.environ, {'BLOB_READ_WRITE_TOKEN': TOKEN}):
            for raw in (b'{}',b'not-json'):
                with patch('cloudsync.open_blob',return_value=Response(raw)):
                    with self.assertRaises(ValueError):cloudsync.read_state()
            with patch('cloudsync.MAX_SYNC_BYTES',10),patch('cloudsync.open_blob',return_value=Response(b'x'*11)):
                with self.assertRaises(ValueError):cloudsync.read_state()

    def test_api_auth_csrf_size_errors_and_conflict_do_not_expose_credentials(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def request(method='GET',headers=None,body=None):
            connection=HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            connection.request(method,'/api/sync',body=body,headers=headers or {})
            response=connection.getresponse();result=(response.status,dict(response.getheaders()),response.read());connection.close();return result
        headers={'X-Requested-With':'ProximoPasso','Content-Type':'application/json'}
        try:
            with patch.dict(os.environ,{'APP_PASSWORD':'test-only'}):self.assertEqual(request()[0],401)
            with patch.dict(os.environ,{'APP_PASSWORD':''}),patch('server.read_state',return_value={'configured':False}) as read:
                self.assertEqual(request()[0],403)
                self.assertEqual(request(headers={**headers,'Sec-Fetch-Site':'cross-site'})[0],403)
                read.assert_not_called()
                status,reply,body=request(headers=headers);self.assertEqual(status,200);self.assertEqual(reply['Cache-Control'],'no-store')
            with patch('server.write_state',side_effect=cloudsync.Conflict):self.assertEqual(request('POST',headers,'{}')[0],409)
            with patch('server.read_state',side_effect=OSError('private token must not escape')):
                status,_,body=request(headers=headers);self.assertEqual(status,503);self.assertNotIn(b'private token',body)
            self.assertEqual(request('POST',headers,'{bad')[0],400)
            self.assertEqual(request('POST',{'Content-Type':'application/json'},'{}')[0],403)
            self.assertEqual(request('POST',{**headers,'Content-Length':str(cloudsync.MAX_SYNC_BYTES+1)},'{}')[0],413)
            self.assertEqual(request('POST',{'X-Requested-With':'ProximoPasso','Content-Type':'text/plain'},'{}')[0],415)
        finally:
            server.shutdown();server.server_close();thread.join()
