"""Versioned private records. Keep a revision chain until the owner erases it."""
from contextlib import contextmanager, closing
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import uuid

VERSION = 1
KINDS = {"fact", "preference", "identity", "experience", "claim", "skill", "goal", "policy", "exchange", "knowledge"}
MAX_RECORDS = 10000
MAX_EXCHANGES = 500
HISTORY_BYTES = 4 * 1024 * 1024
MAX_BYTES = 32 * 1024 * 1024
FIELDS = "id,scope,kind,topic,value,source,created,previous,status"
STOP = frozenset("a an and are as at be by can do for from how i in is it me my of on or our please that the this to we what which with you your use return only reply give just result usual standard now".split())


def clean(text, limit=1200):
    if not isinstance(text, str) or not text.strip() or not text.isprintable() or len(text.encode()) > limit:
        raise ValueError(f"Expected one printable line of 1–{limit} bytes.")
    return text.strip()


def terms(text):
    return set(re.findall(r"\w+", text.casefold())) - STOP


# Small retrieval vocabulary for common work terms. Never expand a subject
# name or a value, and never use a related word to override an exact topic.
_RELATED = (
    "location premises site venue office building",
    "deadline due finish finished completion cutoff",
    "cost price charge fee",
    "bill billing invoice invoicing",
    "telephone phone tel",
    "shipping shipment dispatch delivery",
    "manager supervisor lead head",
    "author writer creator",
    "review reviews reviewer reviewing",
    "start beginning begins kickoff",
    "colour color",
    "currency denomination",
    "quantity count number",
)
_FAMILY = {word: group for group in _RELATED for word in group.split()}


def _related(word):
    if word.endswith("ing") and len(word) > 6:
        yield word[:-3]
    if word.endswith("s") and len(word) > 4:
        yield word[:-1]
    yield from _FAMILY.get(word, "").split()


def _evidence(rows, words, question):
    """Only named topics. A subject by itself cannot substantiate a field."""
    expanded = words | {alias for word in words for alias in _related(word)}
    requested = set()
    best = ()
    matches = []
    for row in rows:
        keys = [w for w in re.findall(r"\w+", row["topic"]) if w not in STOP]
        if len(keys) > 1 and keys[-1] in words:
            requested.add(keys[-1])
        if not keys or keys[0] not in words:
            continue
        fields = set(keys[1:])
        if fields and (not fields & expanded or any(k.isnumeric() and k not in words for k in fields)):
            continue
        exact = fields & words
        score = (len(exact), len(fields & expanded), -len(fields))
        if score > best:
            best, matches = score, [row]
        elif score == best:
            matches.append(row)
    # Do not break a tie by insertion date or leak one of several alternatives.
    if len(matches) != 1:
        return []
    row = matches[0]
    # An explicitly requested field known elsewhere in the profile is not
    # implied by a related record about this subject.
    topic = terms(row["topic"])
    support = topic | terms(row["value"])
    if not requested <= support:
        return []
    # Check modifiers in a compound label (e.g. "Oak badge expiry" vs
    # "Oak badge"). Stop at clause boundaries, not across the whole prompt.
    label = [w for w in re.findall(r"\w+", row["topic"]) if w not in STOP]
    subject = label[0]
    for phrase in re.findall(r"\w+(?:[ \t]+\w+)*", question.casefold()):
        parts = phrase.split()
        if subject not in parts:
            continue
        tail = parts[parts.index(subject) + 1:]
        if not tail or STOP.intersection(tail):
            continue
        # Only compare label extensions and substitutions. Free-form verbs
        # between a subject and its field are not themselves field names.
        if tail[:len(label)-1] == label[1:] or len(tail) == len(label)-1:
            if any(w not in support and not support.intersection(_related(w)) for w in tail):
                return []
    return matches


def canonical(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()


def unique(items):
    d = dict(items)
    if len(d) != len(items):
        raise ValueError("Duplicate backup key.")
    return d


def private(path, *, directory=False):
    info = path.lstat()
    mode = info.st_mode
    if not (stat.S_ISDIR(mode) if directory else stat.S_ISREG(mode) and info.st_nlink == 1):
        raise ValueError("Expected a private local directory or single file.")
    if hasattr(os, "getuid") and (info.st_uid != os.getuid() or mode & 0o077):
        raise ValueError("Owner-only access required.")
    return info


class Store:
    def __init__(self, home=None):
        if home is None:
            private_root = Path(__file__).resolve().parents[2] / ".raven"
            private_root.mkdir(mode=0o700, exist_ok=True)
            private(private_root, directory=True)
            home = private_root / ".raven-owner"
        self.home = Path(home).absolute()
        self.home.mkdir(mode=0o700, exist_ok=True)
        private(self.home, directory=True)
        self.path = self.home / "state.sqlite3"
        try:
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
        self.identity = None
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0 and not db.execute("SELECT 1 FROM sqlite_master").fetchone():
                db.execute("CREATE TABLE owner (uuid TEXT PRIMARY KEY)")
                db.execute("INSERT INTO owner VALUES (?)", (str(uuid.uuid4()),))
                db.execute("""CREATE TABLE records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL, kind TEXT NOT NULL,
                    topic TEXT NOT NULL, value TEXT NOT NULL, source TEXT NOT NULL, created TEXT NOT NULL,
                    previous INTEGER UNIQUE, status TEXT NOT NULL)""")
                db.execute("CREATE UNIQUE INDEX current ON records(scope,kind,topic) WHERE status='current'")
                db.execute(f"PRAGMA user_version={VERSION}")
            elif version != VERSION:
                raise ValueError("Unknown owner schema, no migration attempted.")
            self.identity, = db.execute("SELECT uuid FROM owner").fetchone()
            uuid.UUID(self.identity)
            db.execute("CREATE TABLE IF NOT EXISTS unreviewed (scope TEXT PRIMARY KEY)")

    @contextmanager
    def connect(self, *, write=True):
        private(self.home, directory=True)
        private(self.path)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA secure_delete=ON")
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                # Validate against the database held by this transaction, including
                # when the profile was replaced after the session was opened.
                if self.identity is not None:
                    owner = db.execute("SELECT uuid FROM owner").fetchone()
                    if owner is None or owner[0] != self.identity:
                        raise ValueError("Owner profile changed. Stop and inspect the private directory.")
                yield db

    def pending_review(self, scope):
        with self.connect(write=False) as db:
            return bool(db.execute("SELECT 1 FROM unreviewed WHERE scope=?", (scope,)).fetchone())

    def approve_import(self, scope):
        with self.connect() as db:
            if not db.execute("DELETE FROM unreviewed WHERE scope=?", (scope,)).rowcount:
                raise ValueError("No pending import in this scope.")

    def save(self, scope, kind, topic, value, *, source="owner", replaces=None):
        if kind not in KINDS:
            raise ValueError("Unsupported record kind.")
        scope = clean(scope, 1024)
        topic = clean(clean(topic, 120).casefold(), 120)
        value, source = clean(value, 65536 if kind == "exchange" else 1200), clean(source, 256)
        with self.connect() as db:
            if db.execute("SELECT count(*) FROM records").fetchone()[0] >= MAX_RECORDS:
                raise ValueError("Owner record limit reached. No records removed.")
            if kind == "exchange":
                count, size = db.execute("SELECT count(*), total(length(CAST(value AS BLOB))) "
                                         "FROM records WHERE kind='exchange'").fetchone()
                if count >= MAX_EXCHANGES or size + len(value.encode()) > HISTORY_BYTES:
                    raise ValueError("Conversation storage full. Remove old exchanges explicitly.")
            if kind in ("fact", "knowledge"):
                other = "knowledge" if kind == "fact" else "fact"
                if db.execute("SELECT 1 FROM records WHERE scope=? AND kind=? AND topic=? AND status='current'",
                              (scope, other, topic)).fetchone():
                    raise ValueError("Existing statement on that topic. Inspect it before adding a conflicting source.")
            old = db.execute("SELECT id FROM records WHERE scope=? AND kind=? AND topic=? AND status='current'",
                             (scope, kind, topic)).fetchone()
            if (old[0] if old else None) != replaces:
                raise ValueError("Topic exists or changed. Inspect the current record before correcting it.")
            if old:
                db.execute("UPDATE records SET status='superseded' WHERE id=?", (replaces,))
            return db.execute("""INSERT INTO records(scope,kind,topic,value,source,created,previous,status)
                                 VALUES (?,?,?,?,?,?,?,'current')""",
                              (scope, kind, topic, value, source, datetime.now(timezone.utc).isoformat(),
                               replaces)).lastrowid

    def get(self, scope, number):
        with self.connect(write=False) as db:
            row = db.execute("SELECT * FROM records WHERE scope=? AND id=? AND status='current'",
                             (scope, number)).fetchone()
            if row is None:
                raise ValueError("No current record with this number here.")
            return dict(row)

    def forget(self, scope, number):
        with self.connect() as db:
            row = db.execute("SELECT * FROM records WHERE scope=? AND id=? AND status='current'",
                             (scope, number)).fetchone()
            if row is None:
                raise ValueError("Check the current record number.")
            return db.execute("DELETE FROM records WHERE scope=? AND kind=? AND topic=?",
                              (scope, row["kind"], row["topic"])).rowcount

    def records(self, scope, *, history=False, kind=None):
        sql = "SELECT * FROM records WHERE scope=?"
        args = [scope]
        if not history:
            sql += " AND status='current'"
        if kind is not None:
            sql += " AND kind=?"
            args.append(kind)
        with self.connect(write=False) as db:
            return [dict(r) for r in db.execute(sql + " ORDER BY id DESC", args)]

    def find(self, scope, question, *, automatic=False):
        if automatic and len(question) > 4096:
            return []
        words = terms(question[:4096])
        if not words:
            return []
        with self.connect(write=False) as db:
            if automatic and db.execute("SELECT 1 FROM unreviewed WHERE scope=?", (scope,)).fetchone():
                return []
            rows = db.execute("""SELECT * FROM records WHERE scope=? AND status='current'
                               AND kind IN ('fact','preference','knowledge','experience')
                               AND (kind!='knowledge' OR substr(source,1,10)>=?)
                               AND (?=0 OR kind!='experience' OR source NOT LIKE 'observation %')""",
                              (scope, date.today().isoformat(), automatic))
            if automatic:
                return [dict(row) for row in _evidence(rows, words, question)]
            rows = [dict(row) for row in rows]
        ranked = []
        for row in rows:
            keys = terms(row["topic"])
            body = terms(row["value"])
            score = 4 * len(keys & words) + len(body & words)
            if score:
                ranked.append((score, row["id"], row))
        # Do not use recency to invent a winner among indistinguishable matches.
        best = sorted(ranked, reverse=True)
        if len(best) > 3:
            cutoff = best[3][0]
            return [r for score, _, r in best[:3] if score > cutoff]
        return [r for _, _, r in best]

    def backup(self):
        with self.connect(write=False) as db:
            rows = [dict(r) for r in db.execute("SELECT * FROM records ORDER BY id")]
            owner = db.execute("SELECT uuid FROM owner").fetchone()[0]
        body = dict(version=VERSION, owner=owner, records=rows)
        data = canonical(dict(body=body, sha256=hashlib.sha256(canonical(body)).hexdigest()))
        if len(data) > MAX_BYTES:
            raise ValueError("Backup too large.")
        name = f"backup-{uuid.uuid4().hex}.json"
        target = self.home / name
        private(self.home, directory=True)
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return name

    def restore(self, name):
        if not re.fullmatch(r"backup-[a-f0-9]{32}\.json", name):
            raise ValueError("Expected a Raven backup filename in the private directory.")
        path = self.home / name
        private(self.home, directory=True)
        expected = private(path)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as f:
            opened = os.fstat(f.fileno())
            if not os.path.samestat(expected, opened) or not os.path.samestat(opened, private(path)):
                raise ValueError("Backup changed while opening.")
            raw = f.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("Backup too large.")
        doc = json.loads(raw, object_pairs_hook=unique)
        body = doc["body"]
        if (set(doc) != {"body", "sha256"} or set(body) != {"version", "owner", "records"}
                or doc["sha256"] != hashlib.sha256(canonical(body)).hexdigest()
                or type(body["version"]) is not int or body["version"] != VERSION
                or not isinstance(body["records"], list) or len(body["records"]) > MAX_RECORDS):
            raise ValueError("Invalid backup or unsupported version.")
        owner = str(uuid.UUID(clean(body["owner"], 36)))
        latest = {}
        with self.connect() as db:
            if db.execute("SELECT 1 FROM records").fetchone():
                raise ValueError("Restore requires an empty profile. Existing records preserved.")
            db.execute("DELETE FROM unreviewed")
            last = count = size = 0
            statements = set()
            for row in body["records"]:
                if not isinstance(row, dict) or set(row) != set(FIELDS.split(',')):
                    raise ValueError("Unknown fields in backup.")
                for key, limit in [('scope',1024), ('topic',120), ('value',65536 if row['kind'] == 'exchange' else 1200), ('source',256), ('created',64)]:
                    if clean(row[key], limit) != row[key]:
                        raise ValueError("Invalid record text.")
                key = row["scope"], row["kind"], row["topic"]
                prev = latest.get(key)
                if (type(row["id"]) is not int or not last < row["id"] < 2**63 - 1 or row["kind"] not in KINDS
                        or row["topic"].casefold() != row["topic"]
                        or datetime.fromisoformat(row["created"]).tzinfo is None
                        or row["status"] not in ("current", "superseded")
                        or row["previous"] is not None and type(row["previous"]) is not int
                        or row["previous"] != (prev["id"] if prev else None)
                        or prev and prev["status"] != "superseded"):
                    raise ValueError("Invalid revision chain.")
                if row["kind"] == "exchange":
                    count += 1
                    size += len(row["value"].encode())
                    if count > MAX_EXCHANGES or size > HISTORY_BYTES:
                        raise ValueError("Restored conversations exceed local limits.")
                    pair = json.loads(row["value"])
                    if (not isinstance(pair, list) or len(pair) != 2 or any(not isinstance(t, str)
                            or not t.strip() or "\0" in t for t in pair)):
                        raise ValueError("Invalid historical exchange.")
                if row["kind"] == "knowledge":
                    stamp, sep, origin = row["source"].partition(" | ")
                    if not sep or not origin.strip() or date.fromisoformat(stamp).isoformat() != stamp:
                        raise ValueError("Missing knowledge source or review date.")
                if row["kind"] in ("fact", "knowledge") and row["status"] == "current":
                    subject = row["scope"], row["topic"]
                    if subject in statements:
                        raise ValueError("Conflicting imported statements.")
                    statements.add(subject)
                # Backups cannot directly activate automation or procedures.
                if row["kind"] in ("policy", "goal", "skill"):
                    row["source"] = "imported/inactive"
                latest[key], last = row, row["id"]
                db.execute(f"INSERT INTO records({FIELDS}) VALUES (?,?,?,?,?,?,?,?,?)",
                           tuple(row[k] for k in FIELDS.split(',')))
            if any(row["status"] != "current" for row in latest.values()):
                raise ValueError("Incomplete revision chain.")
            db.execute("INSERT INTO unreviewed SELECT DISTINCT scope FROM records")
            db.execute("UPDATE owner SET uuid=?", (owner,))
        self.identity = owner
