import logging
import os
import platform
import re
import shutil
import stat
import zipfile

import requests
from PySide6.QtCore import QObject, QPoint, QRectF, QSize, Qt, QThread, Signal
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
                logger.info(f"Latest version: {latest_version} (current version: {self.get_local_version()})")
                desktop_app_url = latest_version_info[f"latest_desktop_{self.desktop_app_device}"]["url"]

                # Verify the desktop_app_url
                if not self._verify_url(desktop_app_url) and False:
                    raise Exception(f"Invalid desktop app URL: {desktop_app_url}")

                local_version = self.get_local_version()
                logger.info(f"Current version is {local_version}")
                if compare_versions(local_version, latest_version) > 0:
                    logger.info(f"Update available: {latest_version}")
                    self.updateAvailable.emit(str(latest_version), desktop_app_url)
                else:
                    logger.info(f"No updates available: running {local_version} latest {latest_version}")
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

    def _verify_url(self, url):
        try:
            response = requests.head(url)
            return response.status_code == 200 and response.headers.get("content-type") == "application/zip"
        except requests.RequestException:
            return False


class DownloadWorker(QObject):
    downloadProgress = Signal(int)
    downloadComplete = Signal(str)

    def __init__(self, version: str, desktop_app_url: str, log_file_path: str):
        super().__init__()
        self.version = version
        self.desktop_app_url = desktop_app_url
        self.log_file_path = log_file_path
        self.is_mac = platform.system() == "Darwin"
        self.is_windows = platform.system() == "Windows"

    def run(self):
        block_size = 8192  # Increase block size for efficiency
        download_dir = os.path.dirname(self.log_file_path)
        zip_file_name = os.path.join(download_dir, f"desktop-app-v{self.version}.zip")

        try:
            start_byte = self._get_start_byte(zip_file_name)

            headers = {}
            if start_byte:
                headers["Range"] = f"bytes={start_byte}-"

            response = requests.get(self.desktop_app_url, headers=headers, stream=True)
            response.raise_for_status()  # Raise an exception for bad status codes
            total_size_in_bytes = int(response.headers.get("content-length", 0)) + start_byte
            progress_bar = start_byte

            mode = "ab" if start_byte else "wb"
            with open(zip_file_name, mode) as file:
                for data in response.iter_content(block_size):
                    if not data:
                        break
                    progress_bar += len(data)
                    file.write(data)

                    percent_completed = int((progress_bar / total_size_in_bytes) * 100)
                    self.downloadProgress.emit(percent_completed)

            # Verify file integrity
            if not self._verify_zip_file(zip_file_name):
                raise Exception("Downloaded zip file is corrupted")

            # Extract the zip file
            extracted_file = self._extract_zip(zip_file_name)
            if extracted_file:
                self.downloadComplete.emit(os.path.abspath(extracted_file))
            else:
                raise Exception("Failed to extract executable from zip file")
        except Exception as e:
            logger.error(f"Error downloading or extracting file: {e}", exc_info=True)
            self.downloadComplete.emit("")

    def _get_start_byte(self, file_name):
        """Determine the byte from which to resume the file download."""
        if os.path.exists(file_name):
            return os.path.getsize(file_name)
        return 0

    def _verify_zip_file(self, zip_file_name):
        try:
            with zipfile.ZipFile(zip_file_name, "r") as zip_ref:
                # Test zip file integrity
                test_result = zip_ref.testzip()
                if test_result is not None:
                    logger.error(f"First bad file in zip: {test_result}")
                    return False
                return True
        except zipfile.BadZipFile:
            logger.error("Bad zip file")
            return False
        except Exception as e:
            logger.error(f"Error verifying zip file: {e}")
            return False

    def _extract_zip(self, zip_file_name):
        try:
            extract_dir = os.path.join(os.path.dirname(self.log_file_path), f"desktop-app-v{self.version}")
            os.makedirs(extract_dir, exist_ok=True)

            with zipfile.ZipFile(zip_file_name, "r") as zip_ref:
                file_list = zip_ref.namelist()

                # Look for .app directory or .exe file
                app_dir = next((f for f in file_list if f.endswith(".app/")), None)
                exe_file = next((f for f in file_list if f.endswith(".exe")), None)

                if app_dir:
                    # Extract the entire .app directory
                    app_name = app_dir.rstrip("/")
                    for file in file_list:
                        if file.startswith(app_dir):
                            info = zip_ref.getinfo(file)
                            target_path = os.path.join(extract_dir, file)

                            # Ensure the parent directory exists
                            parent_dir = os.path.dirname(target_path)
                            os.makedirs(parent_dir, exist_ok=True)

                            # Check if it's a symlink
                            if info.external_attr & 0xA0000000 == 0xA0000000:
                                # It's a symlink, read the link target
                                with zip_ref.open(file) as link_file:
                                    link_target = link_file.read().decode("utf-8")

                                # Remove existing symlink or file
                                if os.path.exists(target_path) or os.path.islink(target_path):
                                    os.remove(target_path)

                                # Create the symlink
                                os.symlink(link_target, target_path)
                            else:
                                # Regular file, extract normally
                                zip_ref.extract(file, extract_dir)

                            # Preserve original permissions and attributes
                            unix_attributes = info.external_attr >> 16
                            if unix_attributes:
                                try:
                                    if not os.path.islink(target_path):
                                        os.chmod(target_path, unix_attributes)
                                except OSError as e:
                                    logger.warning(f"Failed to set permissions for {target_path}: {e}")

                    executable_path = os.path.join(extract_dir, app_name)

                    # Set the bundle bit for the .app directory
                    if self.is_mac:
                        import subprocess

                        try:
                            subprocess.run(["xattr", "-cr", executable_path], check=True)
                            subprocess.run(
                                ["codesign", "--force", "--deep", "--sign", "-", executable_path], check=True
                            )
                        except subprocess.CalledProcessError as e:
                            logger.error(f"Failed to set bundle bit or codesign: {e}")

                    # Set permissions for the entire .app directory
                    for root, dirs, files in os.walk(executable_path):
                        for d in dirs:
                            try:
                                os.chmod(os.path.join(root, d), 0o755)
                            except OSError as e:
                                logger.warning(
                                    f"Failed to set permissions for directory {os.path.join(root, d)}: {e}"
                                )
                        for f in files:
                            try:
                                os.chmod(os.path.join(root, f), 0o755)
                            except OSError as e:
                                logger.warning(
                                    f"Failed to set permissions for file {os.path.join(root, f)}: {e}"
                                )

                elif exe_file:
                    # Extract only the .exe file
                    zip_ref.extract(exe_file, extract_dir)
                    executable_path = os.path.join(extract_dir, exe_file)
                    # Set executable permissions for Windows
                    os.chmod(executable_path, stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR)
                else:
                    logger.error(f"No .app directory or .exe file found in zip: {file_list}")
                    return None

            return os.path.abspath(executable_path)
        except zipfile.BadZipFile as e:
            logger.error(f"Bad zip file: {e}", exc_info=True)
            return None
        except Exception as e:
            logger.error(f"Error extracting zip file: {e}", exc_info=True)
            return None


class AppUpdateModel(QObject):
    updateAvailable = Signal(str, str)
    downloadProgress = Signal(int)
    downloadComplete = Signal(str)
    latest_version = 0
    desktop_app_url = ""

    def __init__(self, log_file_path: str, parent=None):
        super().__init__(parent)
        self.log_file_path = log_file_path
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
        self.download_worker = DownloadWorker(self.latest_version, self.desktop_app_url, self.log_file_path)
        self.download_worker.moveToThread(self.download_thread)

        self.download_worker.downloadProgress.connect(self.on_download_progress)
        self.download_worker.downloadComplete.connect(self.on_download_complete)
        self.download_worker.downloadComplete.connect(self.download_thread.quit)

        self.download_thread.started.connect(self.download_worker.run)
        self.download_thread.start()

    def on_download_progress(self, progress: int):
        self.downloadProgress.emit(progress)

    def on_download_complete(self, executable_file_path: str):
        self.downloadComplete.emit(executable_file_path)


class AppUpdateDialog(QDialog):
    def __init__(self, app_update_model: AppUpdateModel, app_model, log_file_path: str, parent=None):
        super().__init__(parent)
        self.app_update_model = app_update_model
        self.app_model = app_model
        self.setWindowTitle(self.tr("App Update Available"))
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.log_file_path = log_file_path

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(10, 10, 10, 10)  # Add margins for the border
        self.main_layout.setSpacing(0)

        # Create the custom frame
        self.frame = QFrame(self)
        self.frame.setStyleSheet(
            """
            background-color: #222;
            border-radius: 10px;
            border: 1px solid #444;  # Add a border
        """
        )
        self.frame_layout = QVBoxLayout(self.frame)
        self.frame_layout.setContentsMargins(0, 0, 0, 0)
        self.frame_layout.setSpacing(0)

        self.setFixedSize(320, 220)  # Increase size slightly to accommodate the border

        # Add custom title bar
        self.title_bar = CustomTitleBar(self)
        self.frame_layout.addWidget(self.title_bar)

        # Create a QGraphicsView with a QGraphicsScene for background texture
        self.view = QGraphicsView()
        self.view.setStyleSheet("background: transparent; border: none;")
        self.scene = QGraphicsScene(self)
        self.scene.setSceneRect(QRectF(0, 0, 250, 150))

        # Set the gradient background
        gradient = QLinearGradient(0, 0, 0, self.scene.height())
        gradient.setColorAt(0, QColor(23, 23, 23))
        gradient.setColorAt(1, QColor(0, 0, 0))
        brush = QBrush(gradient)
        self.scene.setBackgroundBrush(brush)
        self.view.setScene(self.scene)

        self.frame_layout.addWidget(self.view)

        self.content_layout = QVBoxLayout()
        self.content_layout.setContentsMargins(15, 15, 15, 15)
        self.content_layout.setSpacing(10)

        self.label = QLabel(self.tr("New version available:"))
        self.label.setStyleSheet("color: white; background-color: transparent; font-size: 12px;")
        self.content_layout.addWidget(self.label)

        version_layout = QHBoxLayout()
        version_layout.setSpacing(5)

        self.current_version_label = QLabel(self.tr("Current:"))
        self.current_version_label.setStyleSheet(
            "color: #888; background-color: transparent; font-size: 11px;"
        )
        version_layout.addWidget(self.current_version_label)

        self.current_version = QLabel(git_release())
        self.current_version.setStyleSheet("color: white; background-color: transparent; font-size: 11px;")
        version_layout.addWidget(self.current_version)

        version_layout.addStretch()

        self.new_version_label = QLabel(self.tr("New:"))
        self.new_version_label.setStyleSheet("color: #888; background-color: transparent; font-size: 11px;")
        version_layout.addWidget(self.new_version_label)

        self.new_version = QLabel(str(app_update_model.latest_version))
        self.new_version.setStyleSheet("color: white; background-color: transparent; font-size: 11px;")
        version_layout.addWidget(self.new_version)

        self.content_layout.addLayout(version_layout)

        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setStyleSheet(
            """
            QProgressBar {
                background-color: #3b3b3b;
                border: none;
                border-radius: 3px;
            }
            QProgressBar::chunk {
                background-color: #4444C4;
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
                padding: 8px;
                border: none;
                border-radius: 5px;
                font-family: Beausite Classic;
                color: #ffffff;
                font-size: 12px;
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
        self.downloadButton.setText(self.tr("Downloading..."))
        self.app_update_model.download_update()

    def update_progress(self, value: int):
        self.progress_bar.setValue(value)
        if value < 100:
            self.downloadButton.setText(f"Downloading... {value}%")
        else:
            self.downloadButton.setText(self.tr("Installing..."))

    def on_download_complete(self, executable_file_path: str):
        if not os.path.exists(executable_file_path):
            logger.error(f'Download failed, path="{executable_file_path}" doesn\'t exist')
            self.downloadButton.setText(self.tr("Download Failed"))
            self.accept()
            return

        logger.info(f"Download completed: {executable_file_path} {self.app_model}")
        # We don't need to set the text to "Installing..." here anymore
        # as it's already set when progress reaches 100%

        # Start the installation process
        self.install_update(executable_file_path)

    def install_update(self, executable_file_path: str):
        try:
            switch_to_new_executable(executable_file_path, self.app_model, self.log_file_path)
            self.downloadButton.setText(self.tr("Restarting..."))
        except Exception as e:
            logger.error(f"Error during installation: {e}")
            self.downloadButton.setText(self.tr("Installation Failed"))
        finally:
            self.accept()  # Close the dialog

    def sizeHint(self):
        return QSize(320, 220)  # Update size hint to match new fixed size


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
