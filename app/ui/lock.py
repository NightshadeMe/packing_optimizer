"""
Password lock for the Materials dialog.

The password is read from a `.env` file that sits NEXT TO packaging.db, i.e.
one level above the app/ folder (beside the executable in a frozen build),
under the key LOCK:

    LOCK=my-secret-password

Behaviour
  - opening Materials asks for the password;
  - a correct password unlocks Materials for the rest of the session (until the
    application is closed) — no further prompts;
  - a wrong password / Cancel keeps it locked (next click asks again);
  - if there is no .env file or no non-empty LOCK value, Materials stays
    locked and the user is told where to put it. Opening it without a
    configured password would silently defeat the lock, so it fails closed.

The file is re-read on every attempt, so a changed password applies without
restarting. Note this guards the app's UI only: packaging.db itself is a plain
SQLite file and the .env a plain text file, so protect both with normal file
permissions if that matters.
"""

import hmac
import os

from PySide6.QtWidgets import QInputDialog, QLineEdit, QMessageBox

from app.database.db import DB_PATH

ENV_KEY = "LOCK"


def env_file_path() -> str:
    """`.env` beside packaging.db (one level above the app/ folder)."""
    return os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), ".env")


def read_env_value(path: str, key: str = ENV_KEY) -> str | None:
    """Value of `key` from a dotenv-style file, or None.

    Supports `KEY=value`, `export KEY=value`, single/double quoted values
    (quotes removed, spaces and # kept), full-line # comments, and a trailing
    ` # comment` on unquoted values. If the key appears twice the last wins.
    """
    try:
        with open(path, encoding="utf-8-sig") as fh:      # utf-8-sig: tolerate a BOM
            lines = fh.read().splitlines()
    except OSError:
        return None

    value: str | None = None
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        name, sep, rest = line.partition("=")
        if not sep or name.strip() != key:
            continue
        rest = rest.strip()
        if len(rest) >= 2 and rest[0] == rest[-1] and rest[0] in "\"'":
            value = rest[1:-1]
        else:
            for i, ch in enumerate(rest):                 # strip " # comment"
                if ch == "#" and i > 0 and rest[i - 1].isspace():
                    rest = rest[:i]
                    break
            value = rest.strip()
    return value


class SessionLock:
    """Unlocked state lives for the lifetime of the process."""

    def __init__(self, title: str = "Materials locked"):
        self._title = title
        self._unlocked = False

    @property
    def unlocked(self) -> bool:
        return self._unlocked

    def relock(self):
        self._unlocked = False

    def request_access(self, parent=None) -> bool:
        """True if access is granted (already unlocked, or correct password)."""
        if self._unlocked:
            return True

        path = env_file_path()
        expected = read_env_value(path)
        if not expected:
            QMessageBox.warning(
                parent, self._title,
                "Materials is password protected, but no password is configured.\n\n"
                f"Create this file:\n{path}\n\n"
                f"with a line like:\n{ENV_KEY}=your-password")
            return False

        entered, accepted = QInputDialog.getText(
            parent, self._title, "Enter the password to open Materials:",
            QLineEdit.Password)
        if not accepted:
            return False

        # constant-time comparison; compare bytes so any characters work
        if hmac.compare_digest(entered.encode("utf-8"), expected.encode("utf-8")):
            self._unlocked = True
            return True

        QMessageBox.warning(parent, "Incorrect password",
                            "The password is incorrect.")
        return False


# One lock for the whole application session.
materials_lock = SessionLock()
