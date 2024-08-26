import argparse
import logging
import signal
import sys

from PySide6.QtWidgets import QApplication

from src.log import setup_logging
from src.ui.app_window import AppModel, MainWindow

logger = setup_logging()


def main():
    log_levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

    parser = argparse.ArgumentParser()
    parser.add_argument("--debug", action="store_true", help="Enable debug mode")
    parser.add_argument("--port", type=str, help="Override serial port to connect to")
    parser.add_argument(
        "--log-level", choices=log_levels, default="WARNING", help="Set the log level", type=str.upper
    )
    args = parser.parse_args()

    logging.getLogger().setLevel(level=args.log_level)

    # This makes it so that CTRL+C will kill the program. Not sure why this isn't the default behavior.
    # See also: https://stackoverflow.com/a/5160720/163827
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    app_model = AppModel(port_override=args.port)
    if args.debug:
        app_model.debug_mode = True

    app = QApplication(sys.argv)

    # Set the global style sheet for the application
    app.setStyleSheet(
        """
        QToolTip {
            background-color: #2D2D2D;
            color: white;
            border: 1px solid #767676;
            padding: 2px;
            border-radius:6px;
        }
    """
    )

    main_win = MainWindow(app_model=app_model)
    main_win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
