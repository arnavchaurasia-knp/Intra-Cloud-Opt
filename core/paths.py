"""One check for every path an operator names on a command line.

The tools read and write only under the home folder, the current folder, the repo and the temp folders. Anything else (an external
drive, a shared mount) is opted in with AWSOPT_ALLOWED_DIRS, a list of folders separated like PATH. Symlinks are resolved first,
so a link cannot point the tool outside these folders.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

ENV = "AWSOPT_ALLOWED_DIRS"


def _roots() -> list[str]:
    named = [p for p in os.environ.get(ENV, "").split(os.pathsep) if p]
    roots = [os.path.expanduser("~"), os.getcwd(), str(Path(__file__).resolve().parents[1]), tempfile.gettempdir(), *named]
    return [os.path.realpath(r).rstrip(os.sep) + os.sep for r in roots if os.path.realpath(r) != os.sep]


def safe_path(path):
    """The resolved path, in the type it was given (str or Path); None and "" (option not given) stay as they are.
    Outside the allowed folders: stop."""
    if path is None:
        return None
    if path == "":
        return ""
    kind = Path if isinstance(path, Path) else str
    real = os.path.realpath(path)
    for root in _roots():
        if real + os.sep == root:                                      # the allowed folder itself
            return kind(root.rstrip(os.sep))
        if real.startswith(root):
            return kind(real)
    raise SystemExit(f"STOP: {path} is outside the folders this tool may use. Add its folder to {ENV} to allow it.")
