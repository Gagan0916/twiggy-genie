import asyncio
import unittest
from unittest.mock import patch

from twiggy.boundary import Gate, Window


class AdmissionTests(unittest.IsolatedAsyncioTestCase):
    def test_window_limits_and_recovers(self):
        w = Window(1)
        with patch("twiggy.boundary.time.monotonic", return_value=10):
            self.assertTrue(w.admit("a", 1))
            self.assertFalse(w.admit("a", 1))
            self.assertFalse(w.admit("b", 1))
        with patch("twiggy.boundary.time.monotonic", return_value=71):
            self.assertTrue(w.admit("b", 1))

    async def test_stream_slots_and_disconnect(self):
        entered = asyncio.Queue()

        async def stream(*args):
            await entered.put(True)
            await asyncio.Event().wait()

        gate = Gate(stream)
        gate.hosts = {"localhost"}
        sent = []

        async def send(m):
            if m["type"] == "http.response.start":
                sent.append(m["status"])

        async def receive():
            return {"type": "http.request"}

        async def run(path):
            scope = {
                "type": "http",
                "method": "POST",
                "path": path,
                "headers": [(b"host", b"localhost"), (b"authorization", b"Bearer " + b"a" * 43)],
            }
            await gate(scope, receive, send)

        with patch("twiggy.store.authenticate", return_value=1):
            for path, n, status in (("/api/chat", 1, 409), ("/api/events", 3, 429)):
                tasks = [asyncio.create_task(run(path)) for _ in range(n)]
                try:
                    for _ in tasks:
                        await asyncio.wait_for(entered.get(), 3)
                    await run(path)
                    self.assertEqual(sent.pop(), status)
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
                self.assertFalse(gate.active)

    async def test_chunked_body_and_hosts(self):
        gate = Gate(None)
        gate.hosts = {"trusted"}
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/login",
            "headers": [(b"host", b"trusted")],
        }
        sent = []

        async def send(m):
            if m["type"] == "http.response.start":
                sent.append(m["status"])

        async def receive():
            return {"type": "http.request", "body": b" " * 8192, "more_body": True}

        await gate(scope, receive, send)
        await gate({**scope, "headers": [(b"host", b"unknown")]}, receive, send)
        self.assertEqual(sent, [413, 400])
