import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from twiggy import commerce, store
from twiggy.catalog import Profile


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(directory) / "fixture.sqlite3"
        self.enterContext(patch.object(store, "DB", path))
        self.enterContext(patch.object(store, "STEP", 20))

    def test_upgrade_and_restart(self):
        with store.connection(True) as db:
            db.execute(
                "CREATE TABLE previews(uid INTEGER PRIMARY KEY,digest TEXT UNIQUE,revision INTEGER,snapshot TEXT,expires REAL,stage INTEGER)"
            )
        store.init()
        token = store.register(Profile())["token"]
        uid = store.authenticate(token)
        cart = commerce.edit(uid, commerce.Edit(dish_id="D0001"))
        with store.connection(True) as db:
            db.execute(
                "INSERT INTO previews(uid,digest,revision,snapshot,expires,stage) VALUES(?,?,?,?,?,1)",
                (uid, store.digest("legacy"), cart.revision, cart.model_dump_json(), time.time() + 300),
            )
        store.init()
        self.assertEqual(commerce.view(uid), cart)
        with self.assertRaises(store.Rule):
            commerce.place(uid, "legacy", session=store.digest(token))
        self.assertEqual(store.event_state(uid, store.digest(token)), (cart.revision, []))
        with store.connection(True) as db:
            db.execute("UPDATE tokens SET expires=0")
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertFalse(list(db.execute("PRAGMA foreign_key_check")))
        self.assertIsNone(store.event_state(uid, store.digest(token)))

    def test_tick_preserves_concurrent_cancellation(self):
        store.init()
        user = store.authenticate(store.register(Profile())["token"])
        with store.connection(True) as db:
            db.execute(
                "INSERT INTO orders VALUES(?,?,?,?,'PLACED')", ("sample", user, "{}", time.time() - 25)
            )
        original = store.connection

        @contextmanager
        def interleave(write=False):
            if write:
                with original(True) as db:
                    db.execute("UPDATE orders SET status='CANCELLED' WHERE id='sample'")
            with original(write) as db:
                yield db

        with patch.object(store, "connection", interleave):
            store.simulate()
        with original() as db:
            self.assertEqual(db.execute("SELECT status FROM orders").fetchone()[0], "CANCELLED")
            self.assertIn("active_orders", {r[1] for r in db.execute("PRAGMA index_list(orders)")})

    def test_idle_tick_never_reserves_writer(self):
        store.init()
        with (
            store.connection(True),
            patch.object(store, "connection", wraps=store.connection) as open_db,
        ):
            store.simulate()
            open_db.assert_called_once_with()
