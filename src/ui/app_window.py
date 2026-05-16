import logging
import os
import platform
import shutil
import subprocess
import sys
from concurrent.futures import Future
from enum import Enum
from typing import Optional

from PIL import Image
from PySide6.QtCore import (
    Q_ARG,
    QEvent,
    QMetaObject,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QThread,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from src.app_restart import is_platform_linux, is_platform_mac, is_platform_windows, is_python_executable
from src.assets import resource_path
from src.client.client import Client, ClientState
from src.epub.transfer import process_and_transfer_epub
from src.ui.app_update_dialog import AppUpdateDialog, AppUpdateModel

logger = logging.getLogger(__name__)


class AppModel(QObject):
    updated = Signal(QObject)
    file_dropped = Signal(str)

    def __init__(self, port_override: Optional[str] = None):
        super().__init__()
        self.client = Client(port_override=port_override)
        self.client_thread = QThread()
        self.client.moveToThread(self.client_thread)
        self.client_thread.started.connect(self.client.start)
        self.client_thread.start()

        self.connection_status_model = ConnectionStatusModel(self.client)
        self.device_info_mirror_model = DeviceInfoMirrorModel(self.client)

        self.debug_mode = False

    def toggle_debug_mode(self):
        self.debug_mode = not self.debug_mode
        self.updated.emit(self)

    def restart_device(self):
        self.client.restart()

    def shutdown(self):
        logger.info("Shutting down")
        future = self.client.stop(shutdown=True)
        future.result()
        self.client_thread.exit()
        self.client_thread.wait(300)
        if hasattr(self, "transfer_thread") and self.transfer_thread is not None:
            self.transfer_thread.quit()

    def transfer_file(self, file_path: str, show_message: callable):
        self.transfer_thread = QThread()

        def run_transfer():
            message = process_and_transfer_epub(file_path, self.client)
            show_message(message)

        @Slot()
        def on_transfer_finished():
            # We need to wait() outside of the thread for the thread to finish after it
            # has quit. If we don't, then we get errors about destroying the thread
            # before it has finished, even if the thread has called quit().
            self.transfer_thread.wait()
            self.transfer_thread = None
            self.worker = None

        self.worker = ThreadWorker(self.transfer_thread, run_transfer)
        self.worker.moveToThread(self.transfer_thread)
        self.worker.worker_finished.connect(on_transfer_finished)
        self.transfer_thread.started.connect(self.worker.run)
        self.transfer_thread.start()


# Because the DEVICE_INFO and the MIRROR commands share the same
# output area, we put their models in the same place and emit
# signals to update the UI based on the command that was run
class DeviceInfoMirrorModel(QObject):
    updated = Signal(QObject)

    client: Client
    device_info: str = ""
    mirror_mode: bool = False

    class Widget(Enum):
        NONE = 0
        DEVICE_INFO = 1
        MIRROR = 2

    which_widget: Widget = Widget.NONE

    def __init__(self, client: Client):
        super().__init__()
        self.client = client

    def get_device_info(self):
        logger.debug(f"ui thread is {QThread.currentThread()}")

        def _get_device_info(future: Future):
            returned_device_info = future.result()
            if returned_device_info is not None:
                # info is a dictionary with 3 keys: "device", "version", "serial"
                # set the text to a string that is of the format: key: value\n\key: value\nkey: value
                info = "\n\n".join([f"{k}: {v}" for k, v in returned_device_info.items()])
                self.device_info = "\n\n\n\n" + info
                self.which_widget = DeviceInfoMirrorModel.Widget.DEVICE_INFO
                self.updated.emit(self)
            else:
                logger.error("Failed to get device info")

        returned_device_info_future = self.client.get_device_info()
        returned_device_info_future.add_done_callback(_get_device_info)

    # toggle the mirror mode
    # don't assume that we know what mode the glasses are in
    # check it and then toggle based on that
    def toggle_mirror(self):
        mirror_future = self.client.get_mirror()

        def _toggle_mirror(mirror_future: Future):
            mirror = mirror_future.result()
            if mirror:
                self.client.set_mirror(False)
                self.which_widget = DeviceInfoMirrorModel.Widget.NONE
                self.updated.emit(self)
            else:
                self.client.set_mirror(True)
                self.which_widget = DeviceInfoMirrorModel.Widget.MIRROR
                self.updated.emit(self)

        mirror_future.add_done_callback(_toggle_mirror)


class ConnectionStatusModel(QObject):
    updated = Signal(QObject)

    client: Client = None

    class State(Enum):
        NOT_AVAILABLE = 0
        SEARCHING = 1
        CONNECTED = 2

    usb_status: State = State.NOT_AVAILABLE  # NOT_AVAILABLE: Red, SEARCHING: Yellow, CONNECTED: Green
    connection_status: State = State.NOT_AVAILABLE  # NOT_AVAILABLE: Red, SEARCHING: Yellow, CONNECTED: Green

    def __init__(self, client: Client):
        super().__init__()
        self.client = client

        self.client.update_state.connect(lambda state: self.update_based_on_state(state.state))
        self.update_based_on_state(self.client.state)

    def update_based_on_state(self, state: ClientState.State):
        if state in [
            ClientState.State.CONNECTED,
            ClientState.State.TRANSFERRING_BOOK,
            ClientState.State.UPDATING_FIRMWARE,
            ClientState.State.GETTING_FILE,
        ]:
            self.connection_status = ConnectionStatusModel.State.CONNECTED
            self.usb_status = ConnectionStatusModel.State.CONNECTED
        elif state == ClientState.State.DISCONNECTED:
            self.connection_status = ConnectionStatusModel.State.NOT_AVAILABLE
            self.usb_status = ConnectionStatusModel.State.NOT_AVAILABLE
        elif state == ClientState.State.SEARCHING:
            self.connection_status = ConnectionStatusModel.State.NOT_AVAILABLE
            self.usb_status = ConnectionStatusModel.State.SEARCHING
        elif state == ClientState.State.NOT_FOUND:
            self.connection_status = ConnectionStatusModel.State.NOT_AVAILABLE
            self.usb_status = ConnectionStatusModel.State.NOT_AVAILABLE
        self.updated.emit(self)


class ConnectionCirclesWidget(QWidget):
    def __init__(self, model: ConnectionStatusModel):
        super().__init__()

        self.model = model
        self.model.updated.connect(self.update_model)

        self.setMinimumSize(150, 150)
        self.setMouseTracking(True)  # Enable mouse tracking for hover events

        # Set up QToolTip font
        tooltip_font = QFont("Beausite Classic", 10)
        tooltip_font.setWeight(QFont.Weight.Light)
        QToolTip.setFont(tooltip_font)

    @Slot(ConnectionStatusModel)
    def update_model(self, model: ConnectionStatusModel):
        self.model = model
        self.update()

    def paintEvent(self, event):
        # There is maybe a race condition here that we haven't tracked down yet where sometimes we get:
        #
        # QPainter::begin: A paint device can only be painted by one painter at a time.
        # QPainter::setCompositionMode: Painter not active
        # QPainter::fillRect: Painter not active
        # QPainter::fillRect: Painter not active
        #
        # It happens after a file upload -- it just puts out that warning most of the time. But sometimes
        # it causes a seg fault. We're not sure why yet. And it's just a guess that this construction of
        # a QPainter is the cause.
        painter = QPainter(self)

        # Make sure we don't go out of bounds
        painter.setClipRect(self.rect())

        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        colors = [Qt.GlobalColor.darkRed, Qt.GlobalColor.darkYellow, Qt.GlobalColor.darkGreen]

        width = self.width()
        height = self.height()
        circle_radius = int(min(width, height) * 0.15)  # Adjust this factor as needed

        # Calculate positions for circles
        left_circle_x = int(width * 0.3)
        right_circle_x = int(width * 0.7)
        circle_y = int(height * 0.3)

        self.draw_feathered_circle(
            painter, left_circle_x, circle_y, circle_radius, colors[self.model.usb_status.value]
        )
        self.draw_feathered_circle(
            painter, right_circle_x, circle_y, circle_radius, colors[self.model.connection_status.value]
        )

        # Add captions with white text
        painter.setFont(
            QFont("Beausite Classic", int(min(width, height) * 0.06))
        )  # Adjust font size based on widget size
        painter.setPen(Qt.GlobalColor.white)

        left_text_rect = QRectF(
            left_circle_x - int(width * 0.5 / 2), int(height * 0.45), int(width * 0.5), int(height * 0.3)
        )
        right_text_rect = QRectF(
            right_circle_x - int(width * 0.5 / 2), int(height * 0.45), int(width * 0.5), int(height * 0.3)
        )

        painter.drawText(left_text_rect, Qt.AlignmentFlag.AlignCenter, "Sol Reader\nDetected")
        painter.drawText(right_text_rect, Qt.AlignmentFlag.AlignCenter, "Connection\nStatus")

    def draw_feathered_circle(self, painter, x, y, radius, color):
        gradient = QRadialGradient(x, y, radius)
        gradient.setColorAt(0, color)
        gradient.setColorAt(0.7, color)
        gradient.setColorAt(1, QColor(color).lighter(200))

        painter.setBrush(gradient)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(x - radius, y - radius, radius * 2, radius * 2)

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            width = self.width()
            height = self.height()
            circle_radius = int(min(width, height) * 0.15)
            left_circle_x = int(width * 0.3)
            right_circle_x = int(width * 0.7)
            circle_y = int(height * 0.3)

            left_circle_rect = QRectF(
                left_circle_x - circle_radius, circle_y - circle_radius, circle_radius * 2, circle_radius * 2
            )
            right_circle_rect = QRectF(
                right_circle_x - circle_radius, circle_y - circle_radius, circle_radius * 2, circle_radius * 2
            )

            pos = event.pos()
            point_f = QPointF(pos)  # Convert QPoint to QPointF

            if left_circle_rect.contains(point_f):
                QToolTip.showText(event.globalPos(), self.get_usb_status_info())
            elif right_circle_rect.contains(point_f):
                QToolTip.showText(event.globalPos(), self.get_connection_status_info())
            else:
                QToolTip.hideText()

        return super().event(event)

    def get_usb_status_info(self):
        statuses = ["Not detected", "Detecting", "Detected"]
        return f"Sol Reader Status: {statuses[self.model.usb_status.value]}"

    def get_connection_status_info(self):
        statuses = ["Disconnected", "Connecting", "Connected"]
        return f"Connection Status: {statuses[self.model.connection_status.value]}"


class DragDropButton(QPushButton):
    def __init__(self, file_dropped_signal, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setAcceptDrops(True)
        self.file_dropped = file_dropped_signal

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent):
        for url in event.mimeData().urls():
            file_path = url.toLocalFile()
            if file_path:
                self.file_dropped.emit(file_path)
                break  # Process only the first file if multiple files are dropped

    def mousePressEvent(self, event):
        if self.isEnabled():
            super().mousePressEvent(event)
            file_path, _ = QFileDialog.getOpenFileName(self, "Select File", "", "All Files (*)")
            self.file_dropped.emit(file_path)
        else:
            event.ignore()


class TitleWidget(QWidget):
    def __init__(self, text, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 20, 0)  # Increased right padding

        self.label = QLabel(text)
        self.label.setFont(QFont("Beausite Classic", 14))
        self.label.setStyleSheet("color: white; background-color: transparent;")
        layout.addWidget(self.label)

        self.setStyleSheet(
            """
            background-color: #222;
        """
        )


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
            padding-right: 0px;  /* Add extra space to the right */
            padding-left: 10px;
        """
        )

        # Title label
        self.title = TitleWidget("Sol Book Uploader")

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

    def sizeHint(self):
        return QSize(300, 30)  # Suggest a default width for the entire title bar

    def mousePressEvent(self, event):
        self.oldPos = event.globalPosition().toPoint()

    def mouseMoveEvent(self, event):
        delta = QPoint(event.globalPosition().toPoint() - self.oldPos)
        self.window().move(self.window().pos() + delta)
        self.oldPos = event.globalPosition().toPoint()


class ClickableLogoLabel(QLabel):
    def __init__(self, toggle_debug: callable, parent=None):
        super().__init__(parent)
        self.click_count = 0
        self.last_click_time = 0
        self.click_timer = QTimer(self)

        def reset_click_count():
            self.click_count = 0

        self.click_timer.timeout.connect(reset_click_count)
        self.click_timer.setSingleShot(True)

        self.toggle_debug = toggle_debug

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            current_time = event.timestamp()
            if current_time - self.last_click_time <= 3000:  # 3 seconds
                self.click_count += 1
                if self.click_count == 4:
                    self.click_count = 0
                    self.toggle_debug()
            else:
                self.click_count = 1

            self.last_click_time = current_time
            self.click_timer.start(3000)  # Reset after 3 seconds of inactivity

        super().mousePressEvent(event)


class MirrorLabelWidget(QLabel):
    def __init__(self, device_info_mirror_model: DeviceInfoMirrorModel):
        super().__init__()
        self.setFixedSize(256, 256)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.model = device_info_mirror_model
        self.model.client.update_mirror_bytes.connect(self.update_mirror)

    def update_mirror(self, data):
        image = Image.frombytes("1", (256, 256), data)
        off_white = (230, 230, 230)
        off_black = (40, 40, 40)
        image_rgb = Image.new("RGB", image.size, off_white)
        pixels = image.load()
        pixels_rgb = image_rgb.load()
        for y in range(image.size[1]):
            for x in range(image.size[0]):
                if pixels[x, y] == 0:
                    pixels_rgb[x, y] = off_black
        image_data = image_rgb.tobytes()
        qimage = QImage(image_data, image_rgb.width, image_rgb.height, QImage.Format.Format_RGB888)
        pixmap = QPixmap.fromImage(qimage)
        self.setPixmap(pixmap)
        self.update()
        # self.updated.emit()


class DeviceInfoLabelWidget(QLabel):
    def __init__(self, device_info_mirror_model: DeviceInfoMirrorModel):
        super().__init__()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet("color: white; background-color: transparent;")
        self.model = device_info_mirror_model
        self.model.updated.connect(self.update_model)

    def update_model(self, model: DeviceInfoMirrorModel):
        self.setText(model.device_info)


class ThreadWorker(QObject):
    worker_finished = Signal()

    def __init__(self, thread: QThread, thing_to_do: callable):
        super().__init__()
        self.thread = thread
        self.thing_to_do = thing_to_do

    def run(self):
        self.thing_to_do()
        self.thread.quit()
        self.worker_finished.emit()


class MainWindow(QWidget):
    def __init__(self, app_model: AppModel, log_file_path: str):
        super().__init__()
        self.app_model = app_model
        self.log_file_path = log_file_path
        self.default_width = 300
        self.default_height = 400
        self.debug_buttons_height = 120
        self.debug_mirror_height = 350

        self.app_model.updated.connect(self.reload)

        # Set fixed sizes for both states
        self.size_without_debug = QSize(self.default_width, self.default_height)
        self.size_with_debug = QSize(self.default_width, self.default_height + self.debug_buttons_height)
        self.size_with_debug_and_mirror = QSize(
            self.default_width, self.default_height + self.debug_buttons_height + self.debug_mirror_height
        )

        # Set initial size and make window non-resizable
        self.setFixedSize(self.size_without_debug)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.MSWindowsFixedSizeDialogHint)

        self.init_ui()

        self.app_update_model = AppUpdateModel(log_file_path)
        # The update server only ships macOS and Windows builds, so skip the
        # check on Linux to avoid a KeyError when parsing the response.
        if not is_platform_linux():
            self.app_update_model.start_check_for_updates()
        self.app_update_model.update_available.connect(self.on_update_available)

        self.move_app_to_applications_folder_on_mac()

    def on_update_available(self, latest_version, desktop_app_url):
        logger.info(f"Update available: {latest_version} Desktop App: {desktop_app_url}")
        if not is_python_executable():
            self.app_update_dialog = AppUpdateDialog(
                self.app_update_model, self.app_model, self.log_file_path
            )
            self.app_update_dialog.show()
        else:
            logger.info("Not updating because not a Python executable: skipping update dialog")

    def reload(self):
        # Unhide the debug buttons if debug mode is enabled
        self.restart_button.setHidden(not self.app_model.debug_mode)
        self.get_device_info_button.setHidden(not self.app_model.debug_mode)
        self.mirror_button.setHidden(not self.app_model.debug_mode)
        if self.app_model.debug_mode:
            if not self.stacked_widget.isHidden():
                self.setFixedSize(self.size_with_debug_and_mirror)
            else:
                self.setFixedSize(self.size_with_debug)
        else:
            self.setFixedSize(self.size_without_debug)

        self.update()

    def device_info_mirror_model_changed(self, model: DeviceInfoMirrorModel):
        if model.which_widget == DeviceInfoMirrorModel.Widget.MIRROR:
            self.stacked_widget.setHidden(False)
            self.stacked_widget.setCurrentIndex(1)
        elif model.which_widget == DeviceInfoMirrorModel.Widget.DEVICE_INFO:
            self.stacked_widget.setHidden(False)
            self.stacked_widget.setCurrentIndex(0)
        else:
            self.stacked_widget.setHidden(True)
        self.reload()

    def init_ui(self):
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        # Create the custom frame
        frame = QFrame(self)
        frame.setStyleSheet("background-color: #222; border-radius: 10px;")
        self.frame_layout = QVBoxLayout(frame)
        self.frame_layout.setContentsMargins(0, 0, 0, 0)

        self.frame_layout.setSpacing(0)  # Eliminate spacing

        # Add custom title bar
        title_bar = CustomTitleBar(self)
        self.frame_layout.addWidget(title_bar)

        # Create a QGraphicsView with a QGraphicsScene for background texture
        view = QGraphicsView()
        # This has an issue where when the window is resized, the background texture moves around
        # On Mac, if you set this width and height to be the max width and height of the window, it works fine
        # But on PC, if you do this, you get scrolling bars on the left and bottom when the window is smallest.
        # There's got to be a better way to do this.
        # Of course, we could bail on this textured background altogether. But I think it looks nice.
        view.setGeometry(
            0, 0, self.default_width - 50, self.default_height - 50
        )  # + self.debug_buttons_height + self.debug_mirror_height)
        scene = QGraphicsScene(self)
        scene.setSceneRect(
            QRectF(0, 0, self.default_width - 50, self.default_height - 50)
        )  # + self.debug_buttons_height + self.debug_mirror_height))

        # Set the wood texture as background using QGraphicsScene
        gradient = QLinearGradient(0, 0, 0, scene.height())
        gradient.setColorAt(0, QColor(23, 23, 23))
        gradient.setColorAt(1, QColor(0, 0, 0))
        brush = QBrush(gradient)

        scene.setBackgroundBrush(brush)
        view.setScene(scene)

        self.main_layout = QVBoxLayout()
        self.main_layout.addWidget(view)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)  # Eliminate spacing
        self.frame_layout.addLayout(self.main_layout)

        self.setWindowTitle("Sol Book Uploader")

        self.layout = QVBoxLayout(view)

        self.layout.setContentsMargins(20, 20, 20, 20)
        self.layout.setSpacing(20)

        self.logo_label = ClickableLogoLabel(self.app_model.toggle_debug_mode)

        image_path = resource_path(os.path.join("assets", "images", "sol-logo.png"))
        pixmap = QPixmap(image_path)

        if pixmap.isNull():
            print("Failed to load image")
        else:
            self.logo_label.setPixmap(
                pixmap.scaled(
                    100, 100, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
                )
            )

        self.logo_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self.file_button = DragDropButton(self.app_model.file_dropped, "Select File\nor Drag and Drop")

        # Set the style sheet
        self.file_button.setStyleSheet(
            """
            QPushButton {
                color: white;  /* Normal text color */
            }
            QPushButton:disabled {
                color: grey;  /* Disabled text color */
            }
        """
        )

        self.file_button.clicked.connect(self.select_file)
        self.app_model.file_dropped.connect(self.select_file)
        self.file_button.setFixedHeight(75)  # Set the height to 75 pixels
        # Disable the button initially
        # It's only enabled after the USB connection is established
        self.file_button.setEnabled(False)

        def update_button_state():
            # Enable the button only when USB is connected (status == 2)
            self.file_button.setEnabled(
                self.app_model.connection_status_model.connection_status
                == ConnectionStatusModel.State.CONNECTED
            )

        self.app_model.connection_status_model.updated.connect(update_button_state)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setOrientation(Qt.Orientation.Horizontal)
        self.progress_bar.setMinimum(0)
        self.progress_bar.setMaximum(100)
        self.progress_bar.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self.app_model.client.update_state.connect(self.update_progress)

        self.restart_button = QPushButton("Restart Sol Reader")
        self.restart_button.clicked.connect(self.app_model.restart_device)
        self.restart_button.setHidden(not self.app_model.debug_mode)

        self.get_device_info_button = QPushButton("Device Info")
        self.get_device_info_button.clicked.connect(self.app_model.device_info_mirror_model.get_device_info)
        self.get_device_info_button.setHidden(not self.app_model.debug_mode)

        self.mirror_button = QPushButton("Mirror")
        self.mirror_button.clicked.connect(self.app_model.device_info_mirror_model.toggle_mirror)
        self.mirror_button.setHidden(not self.app_model.debug_mode)

        # Create the stacked widget
        self.stacked_widget = QStackedWidget()
        self.mirror_label = MirrorLabelWidget(self.app_model.device_info_mirror_model)
        self.mirror_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.app_model.device_info_mirror_model.updated.connect(self.device_info_mirror_model_changed)

        self.device_info_entry = DeviceInfoLabelWidget(self.app_model.device_info_mirror_model)
        self.device_info_entry.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        # Add the widgets to the stacked widget
        self.stacked_widget.addWidget(self.device_info_entry)
        self.stacked_widget.addWidget(self.mirror_label)
        self.stacked_widget.setHidden(True)

        self.layout.addWidget(self.logo_label)
        self.layout.addWidget(self.file_button)
        self.layout.addWidget(self.progress_bar)
        self.circle_widget = ConnectionCirclesWidget(model=self.app_model.connection_status_model)

        self.layout.addWidget(self.circle_widget)

        self.layout.addWidget(self.restart_button)
        self.layout.addWidget(self.get_device_info_button)
        self.layout.addWidget(self.mirror_button)
        self.layout.addWidget(self.stacked_widget)
        self.setLayout(self.frame_layout)

        # Set the stylesheet for dark theme
        self.setStyleSheet(
            """
            QLineEdit {
                background-color: #3b3b3b;
                padding: 8px;
                border: 1px solid #5a5a5a;
                border-radius: 4px;
                color: #ffffff;
            }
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
        """
        )

        self.layout.update()
        self.setFocus()
        # needed because this determines from the model the size of the window
        self.reload()

    def handle_file(self, file_path):
        file_name = os.path.basename(file_path)
        self.file_button.setText(f"Uploading File\n{file_name}")
        # Set the filename as the button's description (appears below the main text)
        self.file_button.setStyleSheet("QPushButton { text-align: center; }")

        def show_message(message: str):
            QMetaObject.invokeMethod(self, self.show_message.__name__, Q_ARG(str, message))

        self.app_model.transfer_file(file_path, show_message)

    def select_file(self, file_path=None):
        if file_path is None:
            # Existing file dialog code
            file_path, _ = QFileDialog.getOpenFileName(self, "Select File", "", "All Files (*)")

        if file_path:
            self.handle_file(file_path)

    def update_progress(self, state: ClientState):
        if state.state == ClientState.State.TRANSFERRING_BOOK:
            self.progress_bar.setValue(state.progress)

    @Slot(str)
    def show_message(self, message):
        self.file_button.setText(message + "\n\nSelect Another File")
        self.progress_bar.setValue(0)

    def closeEvent(self, event):
        self.app_model.shutdown()

    def move_app_to_applications_folder_on_mac(self):
        # Only move to /Applications on Mac
        if not is_platform_mac():
            return

        current_path = QApplication.instance().applicationDirPath()
        logger.info(f"Checking app path, current path: {current_path}")
        while not current_path.endswith(".app"):
            current_path = os.path.dirname(current_path)
            if current_path == "/":  # Reached root, not an .app bundle
                logger.error("Not an .app bundle")
                return

        app_name = os.path.basename(current_path)
        logger.info(f"Checking app path, app name: {app_name}")

        # Check if the app name contains 'sol' and ends with '.app'
        if not is_python_executable() and "sol" in app_name.lower() and app_name.lower().endswith(".app"):
            applications_path = "/Applications"
            logger.info(f"Moving to {applications_path}, current path: {current_path}")

            if not current_path.startswith(applications_path):
                # TODO: Uncomment this when we want to have a button in the show_application_location_dialog
                # that moves the app to the Applications folder
                # try:
                #     new_path = os.path.join(applications_path, app_name)
                #     logger.info(f"Moving to {new_path}")

                #     if os.path.exists(new_path):
                #         logger.info(f"Removing existing app at {new_path}")
                #         shutil.rmtree(new_path)  # Remove existing app if it exists

                #     shutil.move(current_path, new_path)
                #     logger.info(f"Moved to {new_path}")

                #     # Launch the new app
                #     logger.info(f"Launching new app: {new_path}")
                #     subprocess.Popen(["open", new_path])

                #     # Graceful shutdown
                #     logger.info(f"Shutting down")
                #     self.app_model.shutdown()

                #     os._exit(0)

                # except Exception as e:
                #     logger.error(f"Failed to move application: {e}", exc_info=True)
                self.show_application_location_dialog()

    def show_application_location_dialog(self):
        QMessageBox.warning(
            self,
            "Application Location",
            "This application should be in the Applications folder for best performance.\n\n"
            "Please move it manually:\n"
            "1. Quit this application\n"
            "2. Find 'Sol Reader EPUB Uploader' in Finder\n"
            "3. Drag and drop it into the Applications folder\n"
            "4. Restart the app from the Applications folder",
        )
