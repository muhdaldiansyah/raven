"""Owner-only identity, peer pins and bounded, separate human chat history."""
import os
from pathlib import Path
import secrets
import sqlite3

from raven.owner.store import clean, private
from raven.paths import _ROOT


def peer_home():
    root = _ROOT / ".raven"
    for folder in (root, root / ".raven-owner"):
        folder.mkdir(mode=0o700, exist_ok=True)
        private(folder, directory=True)
    return root / ".raven-owner" / "peers"


class Book:
    def __init__(self, home: Path, name: str = ""):
        home.mkdir(mode=0o700, exist_ok=True)
        private(home, directory=True)
        path = home / "contacts.sqlite3"
        try:
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        except FileExistsError:
            pass
        private(path)
        self.db = db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=1)
        try:
            db.executescript("""
                PRAGMA trusted_schema=OFF;
                PRAGMA secure_delete=ON;
                CREATE TABLE IF NOT EXISTS me(key BLOB, name TEXT, port INTEGER);
                CREATE TABLE IF NOT EXISTS peers(id TEXT PRIMARY KEY, name TEXT, ticket TEXT, state TEXT);
                CREATE TABLE IF NOT EXISTS history(peer TEXT, outgoing INTEGER, message TEXT);
            """)
            row = db.execute("SELECT * FROM me").fetchone()
            if not row:
                row = secrets.token_bytes(32), clean(name, 48), 0
                with db:
                    db.execute("INSERT INTO me VALUES(?,?,?)", row)
            self.key, self.name, self.port = row
            if len(self.key) != 32:
                raise ValueError("Invalid identity. Check your private peer directory.")
        except BaseException:
            db.close()
            raise

    def set_port(self, port):
        with self.db:
            self.db.execute("UPDATE me SET port=?", (port,))
        self.port = port

    def peers(self):
        return {key: (name, ticket, state) for key, name, ticket, state in
                self.db.execute("SELECT * FROM peers ORDER BY name,id")}

    def friend(self, key):
        info = self.peers().get(key)
        if not info or info[2] != "friend":
            raise PermissionError("Friendship approval required.")
        return info

    def set(self, key, name, ticket, state):
        peers = self.peers()
        if key not in peers and len(peers) >= 64:
            raise ValueError("Contact list full.")
        if state != "blocked" and peers.get(key, (None, None, None))[2] == "blocked":
            raise PermissionError("Blocked.")
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO peers VALUES (?,?,?,?)",
                            (key, clean(name, 48), ticket, state))

    def update_hint(self, key, hint):
        """Update cached LAN address hint for an already approved friend only."""
        self.friend(key)
        with self.db:
            self.db.execute("UPDATE peers SET ticket=? WHERE id=? AND state='friend'", (hint, key))

    def remove(self, key, block, name=""):
        with self.db:
            if block:
                row = self.db.execute("SELECT name FROM peers WHERE id=?", (key,)).fetchone()
                saved = row[0] if row else clean(name or key[:12], 48)
                self.db.execute("INSERT OR REPLACE INTO peers VALUES (?,?,?,?)", (key, saved, "", "blocked"))
            else:
                self.db.execute("DELETE FROM peers WHERE id=?", (key,))
            self.db.execute("DELETE FROM history WHERE peer=?", (key,))

    def record(self, key, outgoing, text):
        self.friend(key)
        with self.db:
            cur = self.db.execute("INSERT INTO history VALUES(?,?,?)", (key, outgoing, clean(text, 4096)))
            rowid = cur.lastrowid
            self.db.execute("DELETE FROM history WHERE rowid IN "
                            "(SELECT rowid FROM history ORDER BY rowid DESC LIMIT -1 OFFSET 1000)")
        return rowid

    def history_entries(self, key):
        return list(reversed(self.db.execute("SELECT rowid,outgoing,message FROM history WHERE peer=? "
                                             "ORDER BY rowid DESC LIMIT 20", (key,)).fetchall()))

    def history(self, key):
        return [(outgoing, message) for _, outgoing, message in self.history_entries(key)]
