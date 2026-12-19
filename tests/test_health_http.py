"""Exercise the actual HTTP parser without binding a port or touching live state."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import collector
import history
from health import Health


class HttpTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.health = Health(collector.load_config(), start=1)
        self.health.file = Path(tmp.name) / "metrics.db"
        row = {"ts": 60, "cpu": {"temp": 61, "usage": 12}, "gpu": {}}
        self.health.observe(row, 60, 60)
        _, ts, metrics, idle = self.health.jobs.get()
        batch = history.Batch()
        batch.add(ts, metrics, idle)
        db = history.connect(self.health.file)
        with db:
            batch.save(db)
        db.close()
        self.collector = Mock(health=self.health)
        self.collector.snapshot.return_value = row
        self.collector.history_list.return_value = [row]

    def request(self, path, status=200, method="GET", headers=""):
        request = Mock()
        wire = (
            f"{method} {path} HTTP/1.1\r\nHost: localhost:8777\r\n"
            f"Connection: close\r\n{headers}\r\n"
        ).encode()
        request.makefile.return_value = io.BytesIO(wire)
        collector.make_handler(self.collector, 1)(
            request, ("127.0.0.1", 1), SimpleNamespace(server_port=8777)
        )
        response = b"".join(call.args[0] for call in request.sendall.call_args_list)
        head, body = response.split(b"\r\n\r\n", 1)
        self.assertEqual(int(head.split()[1]), status, path)
        return json.loads(body) if b"application/json" in head else body

    def test_routes_and_sse(self):
        self.assertIn(b"app.js", self.request("/"))
        self.assertIn(b"dashboard.js", self.request("/dashboard"))
        row = self.request("/metrics")
        self.assertEqual(self.request("/history"), [row])
        self.collector.wait_newer.side_effect = [(1, row), BrokenPipeError()]
        self.assertEqual(json.loads(self.request("/stream")[6:]), row)

    def test_filters_and_local_actions(self):
        path = "/api/trends?start=0&end=120&metric=temp&device="
        self.assertEqual(self.request(path + "CPU")["rows"][0]["high"], 61)
        self.assertEqual(self.request(path + "GPU")["rows"], [])
        self.request("/api/trends?start=0&end=999999999", 400)
        self.request("/api/sql?start=0&end=10", 400)
        self.request("/config.toml", 403)
        with patch.object(collector, "BASE_DIR", str(self.health.file.parent)):
            self.request("/metrics.db", 403)
        self.request("/api/reset", 403, "POST")
        header = "X-Pulse: 1\r\n"
        self.request(
            "/api/reset", 403, "POST", header + "Origin: https://example.org\r\n"
        )
        self.assertTrue(self.request("/api/status")["peaks"])
        self.request("/api/reset", 200, "POST", header)
        self.assertFalse(self.request("/api/status")["peaks"])
        self.assertEqual(self.request(path + "CPU")["rows"][0]["load"], 12)
