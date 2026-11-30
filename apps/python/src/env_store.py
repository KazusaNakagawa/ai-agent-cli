"""Write credentials to the data home's .env when there is no OS keychain (#642).

Only used on machines without a keychain backend (such as the Docker
container). Values are stored as plain text; the file is kept 0600.
"""
import os
import re
import tempfile
import threading

from src import paths

# Tokens and ids fit this. Anything that could add a line, or mean something to
# dotenv or to a shell sourcing the file, is refused instead of quoted.
_SAFE_VALUE = re.compile(r"[A-Za-z0-9._:/+=-]+")
_lock = threading.Lock()


def target():
    """The .env file written to."""
    return paths.dotenv_paths()[0]


def write(name: str, value: str) -> None:
    """Set ``name`` in the file. Raises ``ValueError`` for an unsafe value."""
    if not _SAFE_VALUE.fullmatch(value):
        raise ValueError(
            f"{name} can only be saved to the .env file when it uses letters, digits "
            "and . _ : / + = - ; add other values to the file by hand."
        )
    _rewrite(name, f"{name}={value}")


def remove(name: str) -> None:
    """Drop every assignment of ``name`` from the file."""
    if target().exists():
        _rewrite(name, None)


def _rewrite(name: str, new_line: str | None) -> None:
    assignment = re.compile(rf"\s*(export\s+)?{re.escape(name)}\s*=")
    with _lock:
        # Resolved so that a symlinked .env stays a symlink.
        path = target().resolve()
        old = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        lines = [line for line in old if not assignment.match(line)]
        if new_line is not None:
            lines.append(new_line)
        # Written beside the file and moved over it, so a crash cannot leave it
        # half-written. mkstemp creates the file 0600.
        fd, tmp = tempfile.mkstemp(prefix=".env.", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write("".join(f"{line}\n" for line in lines))
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
