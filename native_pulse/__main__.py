"""Run a windowed Pulse viewer or the optional fullscreen Wayland kiosk."""

import argparse
import os
import sys
import traceback

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from .display import Display
from .feed import Feed
from .model import Pulse


def show_kiosk(app, panel, output):
    """Wait for the panel on login, and avoid taking over the main monitor."""
    panel.setCursor(Qt.CursorShape.BlankCursor)

    def place(*_):
        screen = next((s for s in app.screens() if s.name() == output), None)
        if screen is None:
            panel.hide()
            print(f"[pulse] waiting for {output}", flush=True)
        elif not panel.isVisible() or panel.screen() != screen:
            panel.setScreen(screen)
            # Qt can share one virtual desktop across both outputs. Give the
            # window the corresponding logical position before requesting fullscreen.
            panel.setGeometry(screen.geometry())
            panel.showFullScreen()
            print(f"[pulse] requested fullscreen on {output}", flush=True)

    app.screenAdded.connect(place)
    app.screenRemoved.connect(place)
    place()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default="http://127.0.0.1:8777")
    parser.add_argument("--kiosk", action="store_true", help="use the sensor panel KWin rule")
    args = parser.parse_args()
    # PyQt aborts on an uncaught slot exception with the default hook.
    # Log it to the journal and let subsequent events run.
    sys.excepthook = traceback.print_exception
    if args.kiosk:
        # Only the user service should restore a kiosk on the next login.
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_DisableSessionManager)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Pulse")
    if args.kiosk:
        # Share the installed placement rule and containment script's prefix.
        app.setDesktopFileName(os.getenv("PANEL_APP_MATCH", "chrome-localhost") + "-pulse")
    model = Pulse()
    panel = Display(model)
    feed = Feed(args.origin, model)
    feed.changed.connect(lambda: panel.refresh(feed.stale))
    if args.kiosk:
        show_kiosk(app, panel, os.getenv("PANEL_OUTPUT") or "HDMI-A-1")
    else:
        panel.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
