"""Run from the checkout with python3 -m unittest discover -s tests."""

import json
import os
import subprocess
import sys
import time
import unittest
from unittest.mock import Mock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PyQt6.QtCore import QBuffer, QIODevice
from PyQt6.QtWidgets import QApplication

from native_pulse.__main__ import show_kiosk
from native_pulse.display import Display
from native_pulse.feed import Feed
from native_pulse.model import Pulse, SAMPLES, TEMP_STEPS, fit_range, rate, rate_limit


class ModelTests(unittest.TestCase):
    def test_partial_and_invalid_sensors_preserve_other_readings(self):
        model = Pulse()
        for ts in (1, 2):
            self.assertTrue(model.record({
                "ts": ts, "cpu": {"usage": "unknown", "temp": 49, "core_loads": [0, 3],
                                   "core_groups": [-1, 3]}, "gpu": {"hotspot": 108},
                "mem": "bad", "net": {"up_bps": float("inf")}, "disk": {"read_bps": float("nan")},
                "drives": [None, {"temp": 35, "label": 17}],
            }))
        self.assertEqual(model.history["cpu.temp"][-1], 49)
        self.assertIsNone(model.history["cpu.usage"][-1])
        self.assertNotIn("core_groups", model.data["cpu"])
        self.assertIsNone(model.history["net.up_bps"][-1])
        self.assertIsNone(model.history["disk.read_bps"][-1])
        self.assertEqual(model.data["drives"][1]["temp"], 35)
        self.assertEqual(model.status["gpu"], "HOT · HOTSPOT 108°")

    def test_rollover_duplicate_and_gap(self):
        model = Pulse()
        for n in range(130):
            self.assertTrue(model.record({"ts": n, "cpu": {"usage": n % 100}}))
        self.assertFalse(model.record({"ts": 129, "cpu": {}}))
        model.record({"ts": 130, "cpu": {}, "gpu": {"vram_used_gb": 4, "vram_total_gb": 16}})
        self.assertEqual(len(model.history["cpu.usage"]), SAMPLES)
        self.assertEqual(model.history["cpu.usage"][0], 11)
        self.assertIsNone(model.history["cpu.usage"][-1])
        self.assertEqual(model.history["gpu.vram"][-1], 25)
        self.assertEqual(model.status["cpu"], "NO DATA")

    def test_alert_confirmation_and_release(self):
        model = Pulse()
        for i in range(9):
            hot = i in (1, 2)
            model.record({"ts": i, "cpu": {"usage": 100}, "gpu": {"usage": 3,
                          "hotspot": 106 if hot else 40}, "mem": {"percent": 96 if hot else 40},
                          "drives": [{"used_pct": 98 if hot else 10}]})
            expected = 4 if 2 <= i <= 6 else 0
            for key in ("gpu", "mem", "store"):
                self.assertEqual(model.alerts[key], expected, (i, key))
            if expected:
                self.assertIn("HOTSPOT 106°", model.status["gpu"])
        self.assertEqual(model.status["cpu"], "BUSY")

    def test_chart_ranges(self):
        self.assertEqual(rate_limit([0, None]), 20 * 1024)
        self.assertEqual(rate_limit([990 * 1024]), 1024 ** 2)
        self.assertEqual(rate_limit([1023 * 1024]), 1024 ** 2)
        self.assertEqual(rate_limit([1023 * 1024 ** 2]), 1024 ** 3)
        self.assertEqual(rate(3 * 1024 ** 3), ("3.00", "GB/s"))
        self.assertIsNone(fit_range([None], TEMP_STEPS, None))
        span = fit_range([45, None, 47], TEMP_STEPS, None)
        self.assertEqual(span[1] - span[0], 20)
        self.assertEqual(span, fit_range([46, 48], TEMP_STEPS, span))
        self.assertGreaterEqual(fit_range([32, 108], TEMP_STEPS, span)[1], 108)


def reply(data):
    buffer = QBuffer()
    buffer.setData(data)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    return buffer


class DisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_wait_for_the_panel_on_login_and_reconnect(self):
        app, panel, main, target = Mock(), Mock(), Mock(), Mock()
        main.name.return_value = "DP-3"
        target.name.return_value = "HDMI-A-1"
        app.screens.return_value = [main]
        with patch("builtins.print"):
            show_kiosk(app, panel, "HDMI-A-1")
            panel.showFullScreen.assert_not_called()
            app.screens.return_value = [main, target]
            app.screenAdded.connect.call_args.args[0](target)
            panel.setScreen.assert_called_once_with(target)
            panel.showFullScreen.assert_called_once()
            panel.hide.reset_mock()
            app.screens.return_value = [main]
            app.screenRemoved.connect.call_args.args[0](target)
            panel.hide.assert_called_once()
            app.screens.return_value = [main, target]
            panel.isVisible.return_value = False
            app.screenAdded.connect.call_args.args[0](target)
            self.assertEqual(panel.showFullScreen.call_count, 2)

    def test_history_stale_disconnect_and_recovery(self):
        model = Pulse()
        with patch.object(Feed, "_get") as get:
            feed = Feed("http://localhost:8777", model)
            past = {"cpu": {}, "ts": time.time() - 10}
            feed._history(reply(json.dumps([past]).encode()))
            self.assertTrue(feed.stale)
            get.assert_called_with("/stream", feed._disconnected)
            feed._read_lines(reply(b": keep-alive\n\ndata: garbage\n\ndata: " +
                                   json.dumps(past).encode() + b"\n\n"))
            self.assertEqual(model.samples, 1)
            self.assertTrue(feed.stale)
            feed._disconnected(None)
            get.assert_called_with("/metrics", feed._snapshot)
            # The live sender's clock can lag ours. Arrival sets the timeout.
            fresh = {"cpu": {"temp": 50}, "ts": time.time() - 300}
            feed._snapshot(reply(json.dumps(fresh).encode()))
            self.assertFalse(feed.stale)
            self.assertTrue(feed.retry.isActive())
            feed.watchdog.timeout.emit()
            self.assertTrue(feed.stale)
            fresh["ts"] += 1
            feed._read_lines(reply(b"data: " + json.dumps(fresh).encode() + b"\n\n"))
            self.assertFalse(feed.stale)
            self.assertEqual(model.samples, 3)

    def test_bad_frame_recovers_at_next_reading(self):
        panel = Display(Pulse())
        with patch.object(panel, "_draw", side_effect=ValueError("test frame")), \
                patch("native_pulse.display.traceback.print_exc") as log:
            error = panel.grab().toImage()
            panel.grab()
            log.assert_called_once()
            self.assertTrue(panel.paint_failed)
        panel.model.record({"ts": 1, "cpu": {"usage": 24}})
        panel.refresh(False)
        self.assertNotEqual(error, panel.grab().toImage())
        self.assertFalse(panel.paint_failed)
        panel.close()

    def test_qt_slot_exception_does_not_abort_process(self):
        # Isolate PyQt's default fatal callback behavior from the test runner.
        probe = """
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication
from native_pulse import __main__ as pulse
def fail():
    raise RuntimeError("slot failure")
def start(self, path, done):
    QTimer.singleShot(0, fail)
    QTimer.singleShot(50, QApplication.instance().quit)
pulse.Feed._get = start
raise SystemExit(pulse.main())
"""
        result = subprocess.run([sys.executable, "-c", probe], timeout=5,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("RuntimeError: slot failure", result.stderr)

    def test_draw_and_fan_lifecycle(self):
        model = Pulse()
        panel = Display(model)
        panel.show()
        empty = panel.grab().toImage()
        for i in range(SAMPLES):
            model.record({"ts": i, "cpu": {"usage": i % 101, "clock": 3300},
                          "gpu": {"fan_rpm": 1200, "temp": 80, "hotspot": 106},
                          "mem": {"percent": 100}, "net": {"down_bps": 2 ** 30},
                          "drives": [{"used_pct": 100, "temp": 65}]})
        panel.refresh(False)
        live = panel.grab().toImage()
        self.assertEqual((live.width(), live.height()), (1024, 600))
        self.assertNotEqual(empty, live)
        self.assertTrue(panel.fan.isActive())
        panel._step()
        self.app.processEvents()
        panel.refresh(True)
        self.assertFalse(panel.fan.isActive())
        self.assertNotEqual(panel.grab().toImage(), live)
        model.record({"ts": 123, "cpu": {}, "gpu": {"fan_rpm": 0}})
        panel.refresh(False)
        self.assertFalse(panel.fan.isActive())
        panel.close()
