import logging
import os
import platform
import re

import requests
from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QBrush, QColor, QLinearGradient
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.app_restart import switch_to_new_executable
from src.version import compare_versions, git_release

logger = logging.getLogger(__name__)


class UpdateCheckWorker(QObject):
    updateAvailable = Signal(str, str)
    noUpdate = Signal()

    def __init__(self):
        self.is_mac = platform.system() == "Darwin"
        self.is_windows = platform.system() == "Windows"
        self.desktop_app_device = "mac_arm" if self.is_mac else "windows"
        super().__init__()

    def run(self):
        try:
            response = requests.get("https://api.sindarin.com/firmware/desktop/")
            response.raise_for_status()
            if response.status_code == 200:
                latest_version_info = response.json()
                logger.debug(f"Latest version info: {latest_version_info}")
                latest_version = latest_version_info[f"latest_desktop_{self.desktop_app_device}"]["version"]
                logger.info(f"Latest version: {latest_version}")
                desktop_app_url = latest_version_info[f"latest_desktop_{self.desktop_app_device}"]["url"]

                local_version = self.get_local_version()
                logger.info(f"Current version is {local_version}")
                if compare_versions(local_version, latest_version) > 0:
                    logger.info(f"Update available: {latest_version}")
                    self.updateAvailable.emit(str(latest_version), desktop_app_url)
                else:
                    logger.info("No updates available.")
                    self.noUpdate.emit()
            else:
                logger.error(f"Error checking for updates: {response.status_code}")
                self.noUpdate.emit()
        except Exception as e:
            logger.error(f"Error checking for updates: {e}")
            self.noUpdate.emit()

    def get_local_version(self) -> str:
        version_str = git_release()
        version_match = re.search(r"(\d+)\.(\d+)\.?(\d+)?", version_str)
        logger.info(f"Version string: {version_str} Version match: {version_match}")
        if version_match:
            return f"{version_match.group(1)}.{version_match.group(2)}.{version_match.group(3) or '0'}"
        return "0.0.0"


class DownloadWorker(QObject):
    downloadProgress = Signal(int)
    downloadComplete = Signal(str)

    def __init__(self, version: str, desktop_app_url: str):
        super().__init__()
        self.version = version
        self.desktop_app_url = desktop_app_url
        self.is_mac = platform.system() == "Darwin"
        self.is_windows = platform.system() == "Windows"

    def run(self):
        block_size = 1024
        files = [(f"desktop-app-v{self.version}.{'app' if self.is_mac else 'exe'}", self.desktop_app_url)]

        try:
            for file_name, url in files:
                start_byte = self._get_start_byte(file_name)

                headers = {}
                if start_byte:
                    headers["Range"] = f"bytes={start_byte}-"

                response = requests.get(url, headers=headers, stream=True)
                total_size_in_bytes = int(response.headers.get("content-length", 0)) + start_byte
                progress_bar = start_byte

                with open(file_name, "ab" if start_byte else "wb") as file:
                    for data in response.iter_content(block_size):
                        progress_bar += len(data)
                        file.write(data)

                        percent_completed = int((progress_bar / total_size_in_bytes) * 100)
                        self.downloadProgress.emit(percent_completed)

            self.downloadComplete.emit(os.path.abspath(files[0][0]))
        except Exception as e:
            logger.error(f"Error downloading file: {e}")
            self.downloadComplete.emit("")

    def _get_start_byte(self, file_name):
        """Determine the byte from which to resume the file download."""
        if os.path.exists(file_name):
            return os.path.getsize(file_name)
        return 0


class AppUpdateModel(QObject):
    updateAvailable = Signal(str, str)
    downloadProgress = Signal(int)
    downloadComplete = Signal(str)
    latest_version = 0
    desktop_app_url = ""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.download_thread = None
        self.download_worker = None
        self.update_check_thread = None
        self.update_check_worker = None

    def start_check_for_updates(self):
        if self.update_check_thread is not None:
            self.update_check_thread.quit()
            self.update_check_thread.wait()

        self.update_check_thread = QThread()
        self.update_check_worker = UpdateCheckWorker()
        self.update_check_worker.moveToThread(self.update_check_thread)

        self.update_check_worker.updateAvailable.connect(self.on_update_available)
        self.update_check_worker.noUpdate.connect(self.on_no_update)
        self.update_check_thread.started.connect(self.update_check_worker.run)

        self.update_check_thread.start()

    def on_update_available(self, latest_version, desktop_app_url):
        logger.info(f"Update available: {latest_version} Desktop App: {desktop_app_url}")
        self.latest_version = latest_version
        self.desktop_app_url = desktop_app_url
        self.updateAvailable.emit(latest_version, desktop_app_url)

        self.update_check_thread.quit()

    def on_no_update(self):
        # Handle no update available scenario
        logger.info("No updates available.")

        self.update_check_thread.quit()

    def download_update(self):
        if self.download_thread is not None:
            self.download_thread.quit()
            self.download_thread.wait()

        self.download_thread = QThread()
        self.download_worker = DownloadWorker(self.latest_version, self.desktop_app_url)
        self.download_worker.moveToThread(self.download_thread)

        self.download_worker.downloadProgress.connect(self.on_download_progress)
        self.download_worker.downloadComplete.connect(self.on_download_complete)
        self.download_worker.downloadComplete.connect(
            self.download_thread.quit
        )  # Ensure thread quits after completion

        self.download_thread.started.connect(self.download_worker.run)
        self.download_thread.start()

    def on_download_progress(self, progress: int):
        self.downloadProgress.emit(progress)

    def on_download_complete(self, executable_file_path: str):
        self.downloadComplete.emit(executable_file_path)


class AppUpdateDialog(QDialog):
    def __init__(self, app_update_model: AppUpdateModel, parent=None):
        super().__init__(parent)
        self.app_update_model = app_update_model
        self.setWindowTitle(self.tr("App Update Available"))
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        # Create the custom frame
        self.frame = QFrame(self)
        self.frame.setStyleSheet("background-color: #222; border-radius: 10px;")
        self.frame_layout = QVBoxLayout(self.frame)
        self.frame_layout.setContentsMargins(0, 0, 0, 0)
        self.frame_layout.setSpacing(0)

        # Add custom title bar
        self.title_bar = CustomTitleBar(self)
        self.frame_layout.addWidget(self.title_bar)

        # Create a QGraphicsView with a QGraphicsScene for background texture
        self.view = QGraphicsView()
        self.view.setStyleSheet("background: transparent; border: none;")
        self.scene = QGraphicsScene(self)
        self.scene.setSceneRect(QRectF(0, 0, 300, 200))

        # Set the gradient background
        gradient = QLinearGradient(0, 0, 0, self.scene.height())
        gradient.setColorAt(0, QColor(23, 23, 23))
        gradient.setColorAt(1, QColor(0, 0, 0))
        brush = QBrush(gradient)
        self.scene.setBackgroundBrush(brush)
        self.view.setScene(self.scene)

        self.frame_layout.addWidget(self.view)

        self.content_layout = QVBoxLayout()
        self.content_layout.setContentsMargins(20, 20, 20, 20)
        self.content_layout.setSpacing(20)

        self.label = QLabel(self.tr("New version is available: ") + str(app_update_model.latest_version))
        self.label.setStyleSheet("color: white; background-color: transparent;")
        self.content_layout.addWidget(self.label)

        self.version_label = QLabel(self.tr("Currently installed version: ") + git_release())
        self.version_label.setStyleSheet("color: white; background-color: transparent;")
        self.content_layout.addWidget(self.version_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setStyleSheet(
            """
            QProgressBar {
                background-color: #3b3b3b;
                border: 1px solid #5a5a5a;
                border-radius: 4px;
                color: white;
            }
            QProgressBar::chunk {
                background-color: #444444;
                border-radius: 3px;
            }
        """
        )
        self.content_layout.addWidget(self.progress_bar)

        self.downloadButton = QPushButton(self.tr("Download Update"))
        self.downloadButton.setStyleSheet(
            """
            QPushButton {
                background-color: #444444;
                padding: 10px;
                border: none;
                border-radius: 10px;
                font-family: Beausite Classic;
                color: #ffffff;
            }
            QPushButton:hover {
                background-color: #555555;
            }
            QPushButton:disabled {
                background-color: #2a2a2a;
                color: #888888;
            }
        """
        )
        self.content_layout.addWidget(self.downloadButton)

        self.view.setLayout(self.content_layout)

        self.main_layout.addWidget(self.frame)
        self.setLayout(self.main_layout)

        self.downloadButton.clicked.connect(self.on_download_clicked)

        self.app_update_model.downloadProgress.connect(self.update_progress)
        self.app_update_model.downloadComplete.connect(self.on_download_complete)

    def on_download_clicked(self):
        self.downloadButton.setEnabled(False)
        self.app_update_model.download_update()

    def update_progress(self, value: int):
        self.progress_bar.setValue(value)

    def on_download_complete(self, executable_file_path: str):
        # Check that executable_file_path exists
        if not os.path.exists(executable_file_path):
            logger.error(f'Download failed, path="{executable_file_path}" doesn\'t exist')
            self.accept()
            return

        logger.info(f"Download completed: {executable_file_path}")
        switch_to_new_executable(executable_file_path)
        self.accept()  # Close the dialog

    def sizeHint(self):
        return QSize(300, 200)


class CustomTitleBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(30)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Background container
        self.background = QWidget()
        self.background.setStyleSheet(
            """
            background-color: #222;
            border-top-left-radius: 5px;
            border-top-right-radius: 5px;
            padding-right: 0px;
            padding-left: 10px;
        """
        )

        # Title label
        self.title = QLabel("App Update")
        self.title.setStyleSheet("color: white; background-color: transparent;")

        # Layout for background container
        bg_layout = QHBoxLayout(self.background)
        bg_layout.setContentsMargins(0, 0, 0, 0)
        bg_layout.addWidget(self.title)

        layout.addWidget(self.background)

        # Add stretch to push close button to the right
        layout.addStretch()

        # Close button
        self.close_button = QPushButton("X")
        self.close_button.setFixedSize(30, 30)
        self.close_button.setStyleSheet(
            """
            QPushButton {
                background-color: #222;
                color: white;
                border-top-right-radius: 5px;
                border-top-left-radius: 5px;
                border-bottom-left-radius: 0;
                border-bottom-right-radius: 0;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #FF0000;
            }
        """
        )

        self.close_button.clicked.connect(self.close_window)
        layout.addWidget(self.close_button)
        self.setLayout(layout)

    def close_window(self):
        self.window().close()

    def mousePressEvent(self, event):
        self.oldPos = event.globalPosition().toPoint()

    def mouseMoveEvent(self, event):
        delta = QPoint(event.globalPosition().toPoint() - self.oldPos)
        self.window().move(self.window().pos() + delta)
        self.oldPos = event.globalPosition().toPoint()
