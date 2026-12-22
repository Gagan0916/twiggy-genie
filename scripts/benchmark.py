"""Use a disposable file, single interpreter and deterministic order data."""

import json
import resource
import statistics
import tempfile
import time
from pathlib import Path

from twiggy import commerce as c
from twiggy import store
from twiggy.catalog import Profile


def measure(fn, n):
    for _ in range(3):
        fn()
    elapsed = []
    cpu = time.process_time_ns()
    for _ in range(n):
        start = time.perf_counter_ns()
        fn()
        elapsed.append((time.perf_counter_ns() - start) / 1e6)
    return {
        "samples": n,
        "p50_ms": round(statistics.median(elapsed), 4),
        "p95_ms": round(sorted(elapsed)[int(0.95 * n) - 1], 4),
        "mean_cpu_ms": round((time.process_time_ns() - cpu) / 1e6 / n, 4),
    }


def main():
    with tempfile.TemporaryDirectory() as td:
        store.DB = Path(td) / "perf.db"
        store.init()
        token = store.register(Profile())["token"]
        uid = store.authenticate(token)
        snap = c.edit(uid, c.Edit(dish_id="D0001")).model_dump_json()
        now = time.time()
        with store.connection(True) as db:
            db.executemany(
                "INSERT INTO orders VALUES(?,?,?,?,'DELIVERED')",
                ((f"finished-{i}", uid, snap, now - i - 200) for i in range(12000)),
            )
            db.executemany(
                "INSERT INTO orders VALUES(?,?,?,?,'PLACED')",
                ((f"live-{i}", uid, snap, now) for i in range(8)),
            )
            plan = [
                row[3]
                for row in db.execute(
                    "EXPLAIN QUERY PLAN SELECT id,created,status FROM orders WHERE status NOT IN ('CANCELLED','DELIVERED')"
                )
            ]
        store.STEP = 100000
        result = {"plan": plan}
        for label, fn in [
            ("simulate", store.simulate),
            ("search", lambda: c.search(uid, c.Filters())),
            ("cart", lambda: c.view(uid)),
            ("token", lambda: store.authenticate(token)),
        ]:
            result[label] = measure(fn, 60)
        result["peak_rss_kib_linux"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
