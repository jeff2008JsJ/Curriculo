import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const script = readFileSync(new URL("../public/cookie-notice.js", import.meta.url), "utf8");
const key = "proximo-passo.cookie-notice.v1";

function render(localStorage) {
  let click;
  let focused = false;
  const dismiss = {
    addEventListener(type, listener) {
      assert.equal(type, "click");
      click = listener;
    },
  };
  const notice = {
    hidden: true,
    querySelector: selector => selector === ".cookie-notice-dismiss" ? dismiss : null,
    closest: selector => selector === "main" ? { focus: () => { focused = true; } } : null,
  };
  const document = {
    activeElement: dismiss,
    querySelector: selector => selector === ".cookie-notice" ? notice : null,
  };
  runInNewContext(script, { document, localStorage });
  return { notice, dismiss: () => click(), focused: () => focused };
}

test("the notice is shown until acknowledged and only writes its own key", () => {
  const saved = new Map([["jefferson.vagas.v1", "existing"]]);
  const storage = { getItem: name => saved.get(name), setItem: (name, value) => saved.set(name, value) };
  const page = render(storage);
  assert.equal(page.notice.hidden, false);
  page.dismiss();
  assert.equal(page.notice.hidden, true);
  assert.equal(page.focused(), true);
  assert.deepEqual([...saved], [["jefferson.vagas.v1", "existing"], [key, "seen"]]);
  assert.equal(render(storage).notice.hidden, true);
});

test("the notice can be dismissed when local storage is blocked", () => {
  const blocked = () => { throw new Error("Storage is blocked"); };
  const page = render({ getItem: blocked, setItem: blocked });
  assert.equal(page.notice.hidden, false);
  page.dismiss();
  assert.equal(page.notice.hidden, true);
});
