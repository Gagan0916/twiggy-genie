"""Identity, transactional state, and an elapsed-time simulator."""

import hashlib
import hmac
import math
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from .catalog import Profile

DB = Path(os.getenv("TWIGGY_DB", "twiggy.sqlite3"))
STEP = float(os.getenv("TWIGGY_STEP_SECONDS", "20"))
if not math.isfinite(STEP) or STEP < 0.1:
    raise ValueError("TWIGGY_STEP_SECONDS must be finite and at least 0.1")
STATES = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")


class Rule(ValueError):
    pass


@contextmanager
def connection(write=False):
    db = sqlite3.connect(DB, isolation_level=None, timeout=6)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def init():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with connection() as db:
        db.commit()
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users(
          id INTEGER PRIMARY KEY, email TEXT UNIQUE, password TEXT, profile TEXT NOT NULL,
          revision INTEGER NOT NULL DEFAULT 0, dialog TEXT NOT NULL DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS tokens(
          digest TEXT PRIMARY KEY, uid INTEGER NOT NULL REFERENCES users(id), expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS cart(
          uid INTEGER REFERENCES users(id), dish TEXT, qty INTEGER CHECK(qty BETWEEN 1 AND 50),
          PRIMARY KEY(uid,dish));
        CREATE TABLE IF NOT EXISTS cart_limits(
          uid INTEGER PRIMARY KEY REFERENCES users(id), constraints_json TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS previews(
          uid INTEGER PRIMARY KEY REFERENCES users(id), digest TEXT UNIQUE NOT NULL,
          revision INTEGER NOT NULL, snapshot TEXT NOT NULL, expires REAL NOT NULL, stage INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS orders(
          id TEXT PRIMARY KEY, uid INTEGER NOT NULL REFERENCES users(id), snapshot TEXT NOT NULL,
          created REAL NOT NULL, status TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS history ON orders(uid,created DESC);
        CREATE INDEX IF NOT EXISTS active_orders ON orders(status,created,id)
          WHERE status NOT IN ('CANCELLED','DELIVERED');
        """)
        # Existing previews have no session binding. Require a new preview after upgrade.
        db.execute("BEGIN IMMEDIATE")
        if "session_digest" not in {r[1] for r in db.execute("PRAGMA table_info(previews)")}:
            db.execute("ALTER TABLE previews ADD COLUMN session_digest TEXT")


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


_HASH_SLOTS = threading.BoundedSemaphore(2)


class Busy(Exception):
    """Transient saturation, with no details about other accounts."""


def password_hash(pw, salt=None):
    if not _HASH_SLOTS.acquire(blocking=False):
        raise Busy()
    try:
        return _derive_password(pw, salt)
    finally:
        _HASH_SLOTS.release()


def _derive_password(pw, salt):
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(
        pw.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=3, maxmem=64 * 1024 * 1024
    )
    return salt + ":" + key.hex()


def issue(db, uid):
    value = secrets.token_urlsafe(32)
    db.execute("INSERT INTO tokens VALUES(?,?,?)", (digest(value), uid, time.time() + 86400))
    return {"token": value}


def register(profile, email=None, password=None):
    hashed = password_hash(password) if password else None
    with connection(True) as db:
        try:
            uid = db.execute(
                "INSERT INTO users(email,password,profile) VALUES(?,?,?)",
                (email, hashed, profile.model_dump_json()),
            ).lastrowid
        except sqlite3.IntegrityError:
            raise Rule("EMAIL_TAKEN: This account already exists.") from None
        return issue(db, uid)


def login(email, pw):
    with connection() as db:
        row = db.execute("SELECT id,password FROM users WHERE email=?", (email,)).fetchone()
    candidate = password_hash(pw, row["password"].split(":")[0] if row else None)
    if not row or not hmac.compare_digest(candidate, row["password"]):
        raise Rule("LOGIN: Check your email and password.")
    with connection(True) as db:
        return issue(db, row["id"])


def authenticate(token):
    with connection() as db:
        row = db.execute(
            "SELECT uid FROM tokens WHERE digest=? AND expires>?", (digest(token), time.time())
        ).fetchone()
        return row[0] if row else None


def profile(db, uid):
    return Profile.model_validate_json(
        db.execute("SELECT profile FROM users WHERE id=?", (uid,)).fetchone()[0]
    )


def changed(db, uid):
    db.execute("UPDATE users SET revision=revision+1, dialog='{}' WHERE id=?", (uid,))
    db.execute("DELETE FROM previews WHERE uid=?", (uid,))


def read_profile(uid):
    with connection() as db:
        return profile(db, uid)


def event_state(uid, session):
    """One short read transaction, including session validation, per poll."""
    with connection() as db:
        current = db.execute(
            "SELECT revision FROM users JOIN tokens ON users.id=tokens.uid "
            "WHERE tokens.uid=? AND tokens.digest=? AND tokens.expires>?",
            (uid, session, time.time()),
        ).fetchone()
        if not current:
            return None
        orders = [
            dict(row)
            for row in db.execute(
                "SELECT id,status FROM orders WHERE uid=? ORDER BY created DESC LIMIT 20", (uid,)
            )
        ]
        return current[0], orders


def simulate():
    now = time.time()
    updates = []
    with connection() as db:
        for row in db.execute(
            "SELECT id,created,status FROM orders WHERE status NOT IN ('CANCELLED','DELIVERED')"
        ):
            status = STATES[min(4, max(0, int((now - row["created"]) / STEP)))]
            if STATES.index(status) > STATES.index(row["status"]):
                updates.append((status, row["id"], row["status"]))
    # If a cancellation won the race, leave its state alone. Idle ticks never reserve the writer.
    if updates:
        with connection(True) as db:
            db.executemany("UPDATE orders SET status=? WHERE id=? AND status=?", updates)
