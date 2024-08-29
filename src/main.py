import argparse
import logging
import os
import signal
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from src.logging_config import setup_logging
from src.ui.app_window import AppModel, MainWindow

if __name__ == "__main__":
    log_levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

    parser = argparse.ArgumentParser(description="Sol Reader EPUB Uploader")
    parser.add_argument("--debug", action="store_true", help="Enable debug mode")
    parser.add_argument("--port", type=str, help="Override serial port to connect to")
    parser.add_argument(
        "--log-level", choices=log_levels, default="INFO", help="Set the log level", type=str.upper
    )
    args = parser.parse_args()

    # Set up logging
    app_data_dir = os.path.join(os.path.expanduser("~"), ".sol_reader_uploader")
    log_file_path = os.path.join(app_data_dir, "sol_reader_uploader.log")
    setup_logging(log_file_path, args.log_level)

    # This makes it so that CTRL+C will kill the program. Not sure why this isn't the default behavior.
    # See also: https://stackoverflow.com/a/5160720/163827
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    logger = logging.getLogger(__name__)
    logger.setLevel(logging.getLevelName(args.log_level))

    logger.info("Starting Sol Reader EPUB Uploader")
    logger.debug(f"Arguments: {args}")

    app = QApplication(sys.argv)
    app_model = AppModel(port_override=args.port)
    if args.debug:
        app_model.debug_mode = True
    window = MainWindow(app_model, log_file_path)
    window.show()
    sys.exit(app.exec())
