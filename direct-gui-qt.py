import sys
import serial
import time
import os
import threading
from PyQt6.QtWidgets import (QApplication, QWidget, QLabel, QLineEdit, QPushButton, 
                             QProgressBar, QVBoxLayout, QHBoxLayout, QFileDialog, QMessageBox)
from PyQt6.QtCore import Qt, QThread, pyqtSignal

CONTROL_SEQUENCE = "uuddlrlr"

class FileUploader(QThread):
    progress = pyqtSignal(int)
    message = pyqtSignal(str)

    def __init__(self, port, baudrate, file_path):
        super().__init__()
        self.port = port
        self.baudrate = baudrate
        self.file_path = file_path

    def serial_wait(self):
        time.sleep(5/1000.0)

    def calculate_checksum(self, data):
        checksum = 0
        for byte in data:
            checksum ^= byte
        return checksum

    def run(self):
        try:
            ser = serial.Serial(self.port, self.baudrate, timeout=1)
        except serial.SerialException as e:
            self.message.emit(f"Error: Could not open serial port {self.port}. {e}")
            return

        if not os.path.isfile(self.file_path):
            self.message.emit(f"Error: File {self.file_path} does not exist.")
            ser.close()
            return

        time.sleep(2)
        file_name = os.path.basename(self.file_path)
        try:
            with open(self.file_path, 'rb') as file:
                file_content = file.read()
        except IOError as e:
            self.message.emit(f"Error: Could not read file {self.file_path}. {e}")
            ser.close()
            return

        file_size = len(file_content)
        checksum = self.calculate_checksum(file_content)

        try:
            ser.write((CONTROL_SEQUENCE + '\n').encode('utf-8'))
            self.serial_wait()
            ser.write((file_name).encode('utf-8'))
            self.serial_wait()
            ser.write((str(file_size) + '\n').encode('utf-8'))
            self.serial_wait()
            chunk_size = 8192
            total_chunks = len(file_content) // chunk_size + (1 if len(file_content) % chunk_size else 0)
            for i in range(0, len(file_content), chunk_size):
                chunk = file_content[i:i+chunk_size]
                ser.write(chunk)
                self.serial_wait()
                self.progress.emit((i // chunk_size + 1) * 100 / total_chunks)
            ser.write(bytes([checksum]))
            self.serial_wait()
            self.message.emit("Success: File uploaded successfully!")
        except serial.SerialException as e:
            self.message.emit(f"Error: Failed to write to serial port. {e}")
        finally:
            ser.close()

class MainWindow(QWidget):
    def __init__(self):
        super().__init__()

        self.init_ui()

    def init_ui(self):
        self.setWindowTitle("Serial File Uploader")

        layout = QVBoxLayout()

        h_layout_port = QHBoxLayout()
        self.port_label = QLabel("Serial Port:")
        self.port_entry = QLineEdit('/dev/cu.usbmodem40963')
        h_layout_port.addWidget(self.port_label)
        h_layout_port.addWidget(self.port_entry)

        h_layout_baudrate = QHBoxLayout()
        self.baudrate_label = QLabel("Baud Rate:")
        self.baudrate_entry = QLineEdit('921600')
        h_layout_baudrate.addWidget(self.baudrate_label)
        h_layout_baudrate.addWidget(self.baudrate_entry)

        self.select_file_button = QPushButton("Select File")
        self.select_file_button.clicked.connect(self.select_file)

        self.progress_bar = QProgressBar()
        self.progress_bar.setOrientation(Qt.Orientation.Horizontal)
        self.progress_bar.setMinimum(0)
        self.progress_bar.setMaximum(100)

        layout.addLayout(h_layout_port)
        layout.addLayout(h_layout_baudrate)
        layout.addWidget(self.select_file_button)
        layout.addWidget(self.progress_bar)

        self.setLayout(layout)

    def select_file(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "Select File")
        if file_path:
            file_name = os.path.basename(file_path)
            self.select_file_button.setText(f"Uploading File: {file_name}")
            self.uploader = FileUploader(self.port_entry.text(), int(self.baudrate_entry.text()), file_path)
            self.uploader.progress.connect(self.update_progress)
            self.uploader.message.connect(self.show_message)
            self.uploader.start()

    def update_progress(self, value):
        self.progress_bar.setValue(value)

    def show_message(self, message):
        QMessageBox.information(self, "Message", message)
        self.select_file_button.setText("Select File")
        self.progress_bar.setValue(0)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    main_win = MainWindow()
    main_win.show()
    sys.exit(app.exec())