import argparse
import logging
import sys
import time

from PIL import Image
from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.client.client import Client, ClientState

logger = logging.getLogger(__name__)

class RemoteControlWindow(QMainWindow):
    sendCommandSignal = pyqtSignal(str)
    
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Serial Remote Control")
        self.setGeometry(100, 100, 300, 400)

        self.c = Client()
        self.c.start()
        if self.c.state != ClientState.State.CONNECTED:
            logger.error("Client is not connected.")
            return

        self.initUI()

    def initUI(self):
        main_layout = QVBoxLayout()

        self.button_up = QPushButton("▲", self)
        self.button_up.clicked.connect(lambda: self.send_command_and_update_display("up"))
        main_layout.addWidget(self.button_up, alignment=Qt.AlignmentFlag.AlignCenter)

        h_layout = QHBoxLayout()
        self.button_left = QPushButton("◀", self)
        self.button_left.clicked.connect(lambda: self.send_command_and_update_display("left"))
        h_layout.addWidget(self.button_left)

        self.button_center = QPushButton("●", self)
        self.button_center.clicked.connect(lambda: self.send_command_and_update_display("enter"))
        h_layout.addWidget(self.button_center)

        self.button_right = QPushButton("▶", self)
        self.button_right.clicked.connect(lambda: self.send_command_and_update_display("right"))
        h_layout.addWidget(self.button_right)

        main_layout.addLayout(h_layout)

        self.button_down = QPushButton("▼", self)
        self.button_down.clicked.connect(lambda: self.send_command_and_update_display("down"))
        main_layout.addWidget(self.button_down, alignment=Qt.AlignmentFlag.AlignCenter)

        self.mirror_label = QLabel()
        self.mirror_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        main_layout.addWidget(self.mirror_label)

        central_widget = QWidget()
        central_widget.setLayout(main_layout)
        self.setCentralWidget(central_widget)

    def update_display(self):
        screenshot = self.c.get_screenshot()
        if screenshot is None:
            logger.error("Failed to get screenshot")
            return

        image = Image.frombytes("1", (256, 256), screenshot, "raw")
        off_white = (230, 230, 230)
        off_black = (40, 40, 40)
        image_rgb = Image.new('RGB', image.size, off_white)
        pixels = image.load()
        pixels_rgb = image_rgb.load()
        for y in range(image.size[1]):
            for x in range(image.size[0]):
                if pixels[x, y] == 0:
                    pixels_rgb[x, y] = off_black
        image_data = image_rgb.tobytes()
        qimage = QImage(image_data, image_rgb.width, image_rgb.height, QImage.Format.Format_RGB888)
        pixmap = QPixmap.fromImage(qimage)
        self.mirror_label.setPixmap(pixmap)
    
    def send_command_and_update_display(self, command):
        if command == "up":
            self.c.remote_up()
        elif command == "down":
            self.c.remote_down()
        elif command == "left":
            self.c.remote_left()
        elif command == "right":
            self.c.remote_right()
        elif command == "enter":
            self.c.remote_enter()
        time.sleep(1)
        self.update_display()

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Up:
            self.c.remote_up()
        elif key == Qt.Key.Key_Down:
            self.c.remote_down()
        elif key == Qt.Key.Key_Left:
            self.c.remote_left()
        elif key == Qt.Key.Key_Right:
            self.c.remote_right()
        elif key == Qt.Key.Key_Enter or key == Qt.Key.Key_Return:
            self.c.remote_enter()
        else:
            text = event.text()
            logger.debug(f"Key pressed: {text}")
            # if text:
            #     self.send_command(text.encode('utf-8').hex())

if __name__ == "__main__":
    # Configure logging
    logging.basicConfig()
    app = QApplication(sys.argv)
    window = RemoteControlWindow()
    window.show()
    sys.exit(app.exec())
