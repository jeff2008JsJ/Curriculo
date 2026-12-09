"""Vercel entrypoint; use the same server and original resume as the Devin App."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app-vagas"))

from server import Handler


class handler(Handler):
    """Explicit entrypoint recognized by Vercel's static Python analysis."""
    require_password = True  # Fail closed even when Vercel system envs are hidden.
