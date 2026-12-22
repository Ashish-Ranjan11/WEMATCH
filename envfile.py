"""Read a .env file into os.environ for local runs.

Only KEY=VALUE lines. Blank lines and # comments are skipped, an optional
"export " prefix is allowed, and matching quotes around a value are removed.
A quoted value may carry a trailing comment (KEY="v"  # note) and may run
over several lines until its closing quote. A quote that never closes, or
text after the closing quote, skips that key with a warning rather than
keeping half a value. A UTF-8 BOM at the start (Windows editors) is dropped.

A quote that never closes stops at the next line that starts a new
upper-case KEY=,
so the keys after it are still read. Lines end only at \n or \r\n; other
Unicode line breaks (U+2028, form feed) stay part of the value. A value with
a NUL byte can't go into the environment, so that key is skipped with a
warning.

Variables already set in the environment win, so Render's dashboard values
and anything passed on the command line are never overridden.
WEMATCH_ENV_FILE points at another file; set it empty to skip loading.
A file that can't be read (missing, a directory, no permission) is skipped,
and so is anything that isn't a regular file (a named pipe would block).
"""
import logging
import os
import re
import stat
from pathlib import Path

LINE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
# inside an open quote, only an upper-case KEY= line counts as the next key,
# so a base64 line ending in "=" (a quoted PEM block) still continues the value
NEXT_KEY = re.compile(r"^(?:export\s+)?[A-Z_][A-Z0-9_]*\s*=")

log = logging.getLogger("wematch.envfile")


def _quoted(value: str, lines: list[str], i: int) -> tuple[str | None, int]:
    """Read a value that starts with a quote, from line i on.
    Returns (value or None if it's malformed, index of the last line used)."""
    q = value[0]
    rest = value[1:]
    parts = []
    j = i
    while True:
        end = rest.find(q)
        if end != -1:
            parts.append(rest[:end])
            tail = rest[end + 1:].strip()
            if tail and not tail.startswith("#"):
                return None, j
            return "\n".join(parts), j
        parts.append(rest)
        j += 1
        # a line that starts a new key means this quote was never closed;
        # leave that line for the next key instead of swallowing it
        if j >= len(lines) or NEXT_KEY.match(lines[j].strip()):
            return None, i  # never closed: only the key's own line is spent
        rest = lines[j]


def _lines(text: str) -> list[str]:
    """Split on \n and \r\n only. str.splitlines() also breaks on U+2028,
    form feed and a few others, which would cut a value in two."""
    return [line[:-1] if line.endswith("\r") else line for line in text.split("\n")]


def parse(text: str) -> dict[str, str]:
    out = {}
    lines = _lines(text.lstrip("\ufeff"))
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line or line.startswith("#"):
            i += 1
            continue
        m = LINE.match(line)
        if not m:
            i += 1
            continue
        key, value = m.group(1), m.group(2).strip()
        if value[:1] in ("'", '"'):
            value, last = _quoted(value, lines, i)
            if value is None:
                log.warning(".env line %d: %s has an unclosed quote or text after "
                            "the closing quote, skipped", i + 1, key)
                i = last + 1
                continue
            i = last + 1
        else:
            if " #" in value or "\t#" in value:
                value = re.split(r"\s#", value, maxsplit=1)[0].rstrip()  # trailing comment
            i += 1
        if "\x00" in value:
            log.warning(".env line %d: %s has a NUL byte, skipped", i, key)
            continue
        out[key] = value
    return out


def _read_regular(path: Path) -> str:
    """The file's text, only if it is a regular file. stat() never opens the
    file, so a named pipe or a device is turned away before it can block."""
    try:
        mode = path.stat().st_mode
    except OSError:
        mode = None  # missing or unreachable: read_text below says which
    if mode is not None and not stat.S_ISREG(mode):
        raise IsADirectoryError(f"{path} is not a regular file")
    return path.read_text(encoding="utf-8-sig")


def load(path: str | Path | None = None) -> dict[str, str]:
    """Set the variables from `path` (default: .env next to this file) that
    aren't already set. Returns what was set. A missing file is fine."""
    if path is None:
        path = os.environ.get("WEMATCH_ENV_FILE", str(Path(__file__).resolve().parent / ".env"))
        if not path:
            return {}
    path = Path(path)
    try:
        text = _read_regular(path)
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as exc:
        # a directory, a pipe or device, a path through a file, no permission, not UTF-8:
        # boot without it rather than not at all
        log.warning("not reading %s: %s", path, exc.__class__.__name__)
        return {}
    added = {}
    for key, value in parse(text).items():
        if key not in os.environ:
            os.environ[key] = value
            added[key] = value
    return added
