import sys
import os
import glob
import time
from PyQt6.QtWidgets import QApplication, QWidget, QVBoxLayout, QLabel, QToolTip
from PyQt6.QtGui import QPainter, QColor, QRadialGradient, QFont
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QThread, QRectF, QEvent, QPointF
import serial
import serial.tools.list_ports

from port_tool import find_control_port

class CircleWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.usb_status = 0  # 0: Red, 1: Yellow, 2: Green
        self.connection_status = 0  # 0: Red, 1: Yellow, 2: Green
        self.setMinimumSize(150, 150)
        self.setMouseTracking(True)  # Enable mouse tracking for hover events

        # Set up QToolTip font
        tooltip_font = QFont("Beausite Classic", 10)
        tooltip_font.setWeight(QFont.Weight.Light)
        QToolTip.setFont(tooltip_font)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        colors = [Qt.GlobalColor.darkRed, Qt.GlobalColor.darkYellow, Qt.GlobalColor.darkGreen]
        
        width = self.width()
        height = self.height()
        circle_radius = int(min(width, height) * 0.15)  # Adjust this factor as needed

        # Calculate positions for circles
        left_circle_x = int(width * 0.3)
        right_circle_x = int(width * 0.7)
        circle_y = int(height * 0.3)

        self.draw_feathered_circle(painter, left_circle_x, circle_y, circle_radius, colors[self.usb_status])
        self.draw_feathered_circle(painter, right_circle_x, circle_y, circle_radius, colors[self.connection_status])

        # Add captions with white text
        painter.setFont(QFont("Beausite Classic", int(min(width, height) * 0.06)))  # Adjust font size based on widget size
        painter.setPen(Qt.GlobalColor.white)

        left_text_rect = QRectF(left_circle_x - int(width*.5/2), int(height * 0.45), int(width * 0.5), int(height * 0.3))
        right_text_rect = QRectF(right_circle_x - int(width*.5/2), int(height * 0.45), int(width * 0.5), int(height * 0.3))

        painter.drawText(left_text_rect, Qt.AlignmentFlag.AlignCenter, "Sol Reader\nDetected")
        painter.drawText(right_text_rect, Qt.AlignmentFlag.AlignCenter, "Connection\nStatus")

    # ... (rest of the class remains the same)

    def draw_feathered_circle(self, painter, x, y, radius, color):
        gradient = QRadialGradient(x, y, radius)
        gradient.setColorAt(0, color)
        gradient.setColorAt(0.7, color)
        gradient.setColorAt(1, QColor(color).lighter(200))
        
        painter.setBrush(gradient)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(x - radius, y - radius, radius * 2, radius * 2)

    def update_usb_status(self, status):
        self.usb_status = status
        self.update()

    def update_connection_status(self, status):
        self.connection_status = status
        self.update()

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            width = self.width()
            height = self.height()
            circle_radius = int(min(width, height) * 0.15)
            left_circle_x = int(width * 0.3)
            right_circle_x = int(width * 0.7)
            circle_y = int(height * 0.3)

            left_circle_rect = QRectF(left_circle_x - circle_radius, circle_y - circle_radius, circle_radius * 2, circle_radius * 2)
            right_circle_rect = QRectF(right_circle_x - circle_radius, circle_y - circle_radius, circle_radius * 2, circle_radius * 2)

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
        return f"Sol Reader Status: {statuses[self.usb_status]}"

    def get_connection_status_info(self):
        statuses = ["Disconnected", "Connecting", "Connected"]
        return f"Connection Status: {statuses[self.connection_status]}"

class USBConnectionThread(QThread):
    usb_status_changed = pyqtSignal(int)
    connection_status_changed = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.last_connect_time = 0
        self.usb_status = 0
        self.connection_status = 0
        self.run_check_connection = True

    def set_check_connection(self, run_check_connection):
        self.run_check_connection = run_check_connection

    def get_check_connection(self):
        return self.run_check_connection

    def run(self):
        while True:
            if not self.run_check_connection:
                time.sleep(0.5)
                continue
            port = find_control_port()
            if port:
                if self.usb_status != 2:
                    self.usb_status = 2  # USB connected (Green)
                    self.usb_status_changed.emit(self.usb_status)
                try:
                    # This is constantly opening and closing the serial port
                    # Probably there's a better way to store off the serial port
                    # and only open it once while still checking the connection
                    with serial.Serial(port, 921600, timeout=1) as ser:
                        current_time = time.time()
                        if (current_time - self.last_connect_time >= 10 or 
                            self.connection_status != 2):
                            connection_result = self.check_connection(ser)
                            if connection_result:
                                self.last_connect_time = current_time
                                if self.connection_status != 2:
                                    self.connection_status = 2  # Connection verified (Green)
                                    self.connection_status_changed.emit(self.connection_status)
                            elif self.connection_status == 2:
                                self.connection_status = 1  # Connection unverified (Yellow)
                                self.connection_status_changed.emit(self.connection_status)
                except serial.SerialException:
                    self.connection_status = 0  # Connection lost (Red)
                    self.connection_status_changed.emit(self.connection_status)
            else:
                if self.usb_status != 0:
                    self.usb_status = 0  # USB disconnected (Red)
                    self.usb_status_changed.emit(self.usb_status)
                if self.connection_status != 0:
                    self.connection_status = 0  # Connection lost (Red)
                    self.connection_status_changed.emit(self.connection_status)
        
            time.sleep(0.5)  # Check every 0.5 seconds

    def check_connection(self, ser):
        changeStatus = True
        if self.connection_status == 2:
            changeStatus = False
        self.connection_status = 1  # Handshake in progress (Yellow)
        if changeStatus:
            self.connection_status_changed.emit(self.connection_status)
        ser.write(b"CONNECT\n")
        # probably can change to readline
        response = ser.read(8).strip().decode()
        if response.startswith("CONNECT"):
            self.connection_status = 2  # Connection established (Green)
            self.connection_status_changed.emit(self.connection_status)
            return True
        else:
            self.connection_status = 0  # Connection failed (Red)
            self.connection_status_changed.emit(self.connection_status)
            return False
        
class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("USB Connection Status")
        layout = QVBoxLayout()
        self.circle_widget = CircleWidget()
        layout.addWidget(self.circle_widget)
        self.setLayout(layout)

        self.usb_thread = USBConnectionThread()
        self.usb_thread.usb_status_changed.connect(self.circle_widget.update_usb_status)
        self.usb_thread.connection_status_changed.connect(self.circle_widget.update_connection_status)
        self.usb_thread.start()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())