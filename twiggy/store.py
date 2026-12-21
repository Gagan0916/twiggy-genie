"""Identity, transactional state, and an elapsed-time simulator."""

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .catalog import Profile

DB = Path(os.getenv("TWIGGY_DB", "twiggy.sqlite3"))
STEP = max(0.1, float(os.getenv("TWIGGY_STEP_SECONDS", "20")))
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
        """)


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def password_hash(pw, salt=None):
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


def dialog(uid, new=None):
    with connection(new is not None) as db:
        if new is not None:
            db.execute("UPDATE users SET dialog=? WHERE id=?", (json.dumps(new), uid))
        else:
            return json.loads(db.execute("SELECT dialog FROM users WHERE id=?", (uid,)).fetchone()[0])


def simulate():
    with connection(True) as db:
        now = time.time()
        for row in db.execute(
            "SELECT id,created,status FROM orders WHERE status NOT IN ('CANCELLED','DELIVERED')"
        ):
            status = STATES[min(4, max(0, int((now - row["created"]) / STEP)))]
            if STATES.index(status) > STATES.index(row["status"]):
                db.execute("UPDATE orders SET status=? WHERE id=?", (status, row["id"]))
