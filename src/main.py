import argparse
import logging
import os
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from src.logging_config import setup_logging
from src.ui.app_window import AppModel, MainWindow

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sol Reader EPUB Uploader")
    parser.add_argument("--debug", action="store_true", help="Enable debug mode")
    parser.add_argument("--log-level", default="INFO", help="Set the logging level")
    parser.add_argument("--port", help="Override the port to use for the USB connection")
    args = parser.parse_args()

    # Set up logging
    app_data_dir = os.path.join(os.path.expanduser("~"), ".sol_reader_uploader")
    log_file_path = os.path.join(app_data_dir, "sol_reader_uploader.log")
    setup_logging(log_file_path)

    logger = logging.getLogger(__name__)
    logger.setLevel(args.log_level.upper())

    logger.info("Starting Sol Reader EPUB Uploader")
    logger.debug(f"Arguments: {args}")

    app = QApplication(sys.argv)
    app_model = AppModel(port_override=args.port)
    window = MainWindow(app_model, log_file_path)
    window.show()
    sys.exit(app.exec())
