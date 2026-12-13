"""Exercise both kiosk launch paths without touching the desktop or user profile."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


LAUNCHER = Path(__file__).resolve().parents[1] / "launch-kiosk.sh"


class LauncherTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        (self.home / ".config").mkdir()
        (self.home / ".config/kwinrulesrc").write_text("[sensor-panel-kiosk]\n")
        (self.home / ".local/share/kwin/scripts/sensorpanelcontain").mkdir(parents=True)
        for tool, body in {
            "curl": "exit 0",
            "google-chrome-stable": 'echo chrome "$@"',
            "python3": '[ "$1" = -c ] || echo "$PWD" "$QT_QPA_PLATFORM" "$@"',
        }.items():
            script = self.home / tool
            script.write_text("#!/bin/sh\n" + body + "\n")
            script.chmod(0o755)

    def launch(self, **overrides):
        env = {"HOME": str(self.home), "PATH": f"{self.home}:{os.defpath}",
               "PANEL_PYTHON": str(self.home / "python3"), **overrides}
        return subprocess.run([LAUNCHER], cwd=self.home, env=env, text=True,
                              capture_output=True, timeout=3)

    def test_chrome_remains_default(self):
        result = self.launch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("chrome --ozone-platform=wayland", result.stdout)
        self.assertIn("--app=http://localhost:8777/designs/pulse/index.html --kiosk", result.stdout)

    def test_native_uses_only_origin_and_no_chrome_profile(self):
        result = self.launch(PANEL_RENDERER="native", PANEL_URL="http://localhost:9000/designs/verdict/")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"{LAUNCHER.parent} wayland -m native_pulse --origin http://localhost:9000 --kiosk",
                      result.stdout)
        self.assertFalse((self.home / ".local/share/sensor-panel-chrome").exists())

    def test_reject_unknown_renderer(self):
        result = self.launch(PANEL_RENDERER="other")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PANEL_RENDERER", result.stderr)
