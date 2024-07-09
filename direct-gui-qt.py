import sys
import serial
import time
import os
import re
import threading
from PIL import Image
from PyQt6.QtWidgets import (QApplication, QWidget, QLabel, QLineEdit, QPushButton, 
                             QProgressBar, QVBoxLayout, QHBoxLayout, QFileDialog, QMessageBox)
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from ebooklib import epub

import os

CONTROL_SEQUENCE = "START_FILE_TRANSFER"
RESTART_SEQUENCE = "RESTART"
DEVICE_INFO_SEQUENCE = "DEVICE_INFO"
MIRROR_COMMAND = "MIRROR"

def get_epub_metadata(epub_path):
    if not os.path.isfile(epub_path):
        raise FileNotFoundError(f"The file '{epub_path}' does not exist.")
    
    try:
        book = epub.read_epub(epub_path)
    except Exception as e:
        raise ValueError(f"Error reading EPUB file: {e}")

    try:
        title = book.get_metadata('DC', 'title')[0][0]
    except IndexError:
        title = "Unknown Title"
    
    try:
        author = book.get_metadata('DC', 'creator')[0][0]
    except IndexError:
        author = "Unknown Author"

    return title, author



def extract_size_remaining(data_string):
    # Regular expression pattern to find the number after FREE_SPACE
    pattern = r'FREE_SPACE,(\d+)'
    match = re.search(pattern, data_string)
    
    if match:
        return int(match.group(1))
    else:
        raise ValueError("FREE_SPACE not found in the string:  " + data_string)
    

class FileUploader(QThread):
    progress = pyqtSignal(int)
    message = pyqtSignal(str)

    def __init__(self, port, baudrate, file_path):
        super().__init__()
        self.port = port
        self.baudrate = baudrate
        self.file_path = file_path

    def serial_wait(self):
        QThread.msleep(5)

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

        QThread.sleep(2)
        file_name = os.path.basename(self.file_path)
        try:
            with open(self.file_path, 'rb') as file:
                file_content = file.read()
        except IOError as e:
            self.message.emit(f"Error: Could not read file {self.file_path}. {e}")
            ser.close()
            return
        
        # Read these from the epub themselves
        # note this only works on ACTUAL epubs, not the currently Sol processed ones.
        file_title, file_author = get_epub_metadata(self.file_path)

        # todo here -- Sol process the epub before sending it.
     
        file_size = len(file_content)
        checksum = self.calculate_checksum(file_content)

        try:
            ser.write((DEVICE_INFO_SEQUENCE + '\n').encode('utf-8'))
            self.serial_wait()
            response = ser.read(8)

            response_str = response.decode('utf-8').strip()
            # Got the command successfully, so now read out the device info.
            if response_str.startswith("SUCCESS"):
                device_info = ser.read(1024)
            else:
                self.message.emit("Error: Failed to get device info.")

            free_space = extract_size_remaining(device_info.decode('utf-8').strip())
            # leave a million bytes as buffer
            if file_size > (free_space - 1000000):
                self.message.emit("Error: Not enough space on device to upload file.")
                print ("Not enough space on device to upload file.")
                return
            else:
                print ("Successful check for free space. Proceeding with file upload. " + str(free_space))    
        except serial.SerialException as e:
            self.message.emit(f"Error: Failed to write to serial port. {e}")
            return

        try:
            print("Writing Control Sequence..." + CONTROL_SEQUENCE)
            ser.write((CONTROL_SEQUENCE + '\n').encode('utf-8'))
            self.serial_wait()
            print("Writing File name..." + " "  + file_name)
            ser.write((file_name).encode('utf-8'))
            self.serial_wait()
            print("Writing File title..." + " "  + file_title)
            ser.write((file_title).encode('utf-8'))
            self.serial_wait()
            print("Writing File author..." + " "  + file_author)
            ser.write((file_author).encode('utf-8'))
            self.serial_wait()
            print("Writing File size..." + " " + str(file_size))
            ser.write((str(file_size) + '\n').encode('utf-8'))
            self.serial_wait()
            print("Writing Checksum..." + " " + str(checksum))
            ser.write((str(checksum) + '\n').encode('utf-8'))
            self.serial_wait()
            chunk_size = 1024
            print("Writing File content...")
            total_chunks = len(file_content) // chunk_size + (1 if len(file_content) % chunk_size else 0)
            for i in range(0, len(file_content), chunk_size):
                chunk = file_content[i:i+chunk_size]
                ser.write(chunk)
                self.serial_wait()
                progress_value = int((i + chunk_size) * 100 / len(file_content))
                self.progress.emit(progress_value)
                QApplication.processEvents()  # Process events to update the progress bar
            self.serial_wait()
            # Read from serial to get the success command
            response = ser.read(8)
             # Decode the response to a string
            response_str = response.decode('utf-8').strip()
            print ("Response from device: " + response_str)
            if response_str.startswith("SUCCESS"):
                self.message.emit("Success: File uploaded successfully!")
            else:
                self.message.emit("Error: Failed to upload file.")
        except serial.SerialException as e:
            print ("Failed to upload file due to serial write error.")
            self.message.emit(f"Error: Failed to write to serial port. {e}")
        finally:
            ser.close()

class MainWindow(QWidget):
    message = pyqtSignal(str)
    def __init__(self):
        super().__init__()

        self.init_ui()

    def initTimer(self):
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.updateImage)
        self.timer.start(100)  # Check every 100 milliseconds

    def updateImage(self):
        total_data = bytearray()
        chunk_size_original = 1024
        chunk_size = chunk_size_original
        # eventually this should be set based on a handsake after the mirror command is sent
        total_size = 8192
        while len(total_data) < total_size:
            if (total_size - len(total_data)) < chunk_size:
                chunk_size = total_size - len(total_data)
            else:
                chunk_size = chunk_size_original
            chunk = self.ser.read(chunk_size)
            total_data.extend(chunk)
            if len(chunk) < chunk_size:
                break  # Stop reading if the chunk size is less than expected (end of data or timeout)
            # Stop reading if we got our full buffer already
            if chunk_size != chunk_size_original:
                break
        if len(total_data) == total_size:
            data = total_data
            # MAGIC NUMBERS HERE TOO -- should receive from device
            image = Image.frombytes('1', (256, 256), data)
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


    def init_ui(self):
        self.setWindowTitle("Sol Book Uploader")
        self.resize(360, 400)  # Width: 600, Height: 400

        layout = QVBoxLayout()

           # Logo and title
        h_layout_logo_title = QHBoxLayout()
        self.logo_label = QLabel()
        pixmap = QPixmap("./sol-logo.png")

        if pixmap.isNull():
            print("Failed to load image")
        else:
            self.logo_label.setPixmap(pixmap.scaled(100, 100, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        self.title_label = QLabel("Book Uploader")
        self.title_label.setStyleSheet("font-size: 24px; color: white; margin-left: 10px;")
        h_layout_logo_title.addWidget(self.logo_label)
        h_layout_logo_title.addWidget(self.title_label)
        h_layout_logo_title.addStretch()

        h_layout_port = QHBoxLayout()
        self.port_label = QLabel("Serial Port:")
        self.port_entry = QLineEdit('/dev/cu.usbmodemsolreader1')
        h_layout_port.addWidget(self.port_label)
        h_layout_port.addWidget(self.port_entry)

        h_layout_baudrate = QHBoxLayout()
        self.baudrate_label = QLabel("Baud Rate:")
        self.baudrate_entry = QLineEdit('921600')
        h_layout_baudrate.addWidget(self.baudrate_label)
        h_layout_baudrate.addWidget(self.baudrate_entry)

        h_layout_file = QHBoxLayout()
        #eventually support drag and drop
        #self.file_label = QLabel("Drag & Drop files or")
        self.file_button = QPushButton("Select File")
        self.file_button.clicked.connect(self.select_file)
        h_layout_file.addWidget(self.file_button)
        
        self.progress_bar = QProgressBar()
        self.progress_bar.setOrientation(Qt.Orientation.Horizontal)
        self.progress_bar.setMinimum(0)
        self.progress_bar.setMaximum(100)

        self.restart_button = QPushButton("Restart Sol Reader")
        self.restart_button.clicked.connect(self.restart_device)

        self.get_device_info_button = QPushButton("Device Info")
        self.get_device_info_button.clicked.connect(self.device_info)

        self.mirror_button = QPushButton("Mirror")
        self.mirror_button.clicked.connect(self.toggle_mirror)

        h_layout_device_info = QHBoxLayout()
        self.device_info_entry = QLabel("   ")
        self.device_info_entry.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h_layout_device_info.addWidget(self.device_info_entry)

        mirror_device = QVBoxLayout()
        self.mirror_label = QLabel()
        self.mirror_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addLayout(h_layout_logo_title)
        #these are useful for debugging
        #layout.addLayout(h_layout_port)
        #layout.addLayout(h_layout_baudrate)
        layout.addLayout(h_layout_file)
        layout.addWidget(self.progress_bar)
        layout.addWidget(self.restart_button)
        layout.addWidget(self.get_device_info_button)
        layout.addLayout(h_layout_device_info)
        layout.addWidget(self.mirror_button)
        layout.addWidget(self.mirror_label)

        self.setLayout(layout)

        # Set the stylesheet for dark theme
        self.setStyleSheet("""
            QWidget {
                background-color: #2c2c2c;
                color: #ffffff;
                font-family: Arial;
                font-size: 14px;
            }
            QLabel {
                background-color: #3b3b3b;
                padding: 8px;
                border-radius: 4px;
            }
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
                border-radius: 4px;
                color: #ffffff;
            }
            QPushButton:hover {
                background-color: #555555;
            }
        """)

        self.setFocus()

    def handle_file(self, file_path):
        file_name = os.path.basename(file_path)
        self.file_button.setText(f"Uploading File: {file_name}")
        self.uploader = FileUploader(self.port_entry.text(), int(self.baudrate_entry.text()), file_path)
        self.uploader.progress.connect(self.update_progress)
        self.uploader.message.connect(self.show_message)
        self.uploader.start()

    def select_file(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "Select File")
        if file_path:
            self.handle_file(file_path)

    # not used yet - still need to figure these out
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            if url.isLocalFile():
                file_path = url.toLocalFile()
                self.handle_file(file_path)
            

    def restart_device(self):
        try:
            ser = serial.Serial(self.port_entry.text(), int(self.baudrate_entry.text()), timeout=1)
        except serial.SerialException as e:
            self.message.emit(f"Error: Could not open serial port {self.port}. {e}")
            return
        try:
            ser.write((RESTART_SEQUENCE + '\n').encode('utf-8'))
            response = ser.read(8)
            # Decode the response to a string
            response_str = response.decode('utf-8').strip()
            if response_str.startswith("SUCCESS"):
                self.message.emit("Success: Restart initiated successfully!")
            else:
                self.message.emit("Error: Failed to restart.")
        except serial.SerialException as e:
            self.message.emit(f"Error: Failed to write to serial port. {e}")
        finally:
            ser.close()

    def device_info(self):
        try:
            ser = serial.Serial(self.port_entry.text(), int(self.baudrate_entry.text()), timeout=1)
        except serial.SerialException as e:
            self.message.emit(f"Error: Could not open serial port {self.port}. {e}")
            return
        try:
            ser.write((DEVICE_INFO_SEQUENCE + '\n').encode('utf-8'))
            response = ser.read(8)
            # Decode the response to a string
            response_str = response.decode('utf-8').strip()
            # Got the command successfully, so now read out the device info.
            if response_str.startswith("SUCCESS"):
                device_info = ser.read(1024)
                self.message.emit(f"Device Info: {device_info.decode('utf-8').strip()}")
                device_info_display_str = device_info.decode('utf-8').strip().replace(',', ':   ')
                device_info_display_str = device_info_display_str.replace(';', '\n')
                #print(f"Device Info: {device_info.decode('utf-8').strip()}")
                self.device_info_entry.setText(device_info_display_str)
                self.message.emit("Success: Got device info successfully!")
            else:
                self.message.emit("Error: Failed to get device info.")
        except serial.SerialException as e:
            self.message.emit(f"Error: Failed to write to serial port. {e}")
        finally:
            ser.close()

    def toggle_mirror(self):
        try:
            ser = serial.Serial(self.port_entry.text(), int(self.baudrate_entry.text()), timeout=1)
        except serial.SerialException as e:
            self.message.emit(f"Error: Could not open serial port {self.port}. {e}")
            return
        try:
            ser.write((MIRROR_COMMAND + '\n').encode('utf-8'))
            response = ser.read(8)

            response_str = response.decode('utf-8').strip()
            # Got the command successfully, so now read out the device info.
            if response_str.startswith("SUCCESS"):
                self.initTimer()
                self.message.emit("Success: Toggled mirror mode!")
            else:
                self.message.emit("Failed to toggle mirror info.")
        except serial.SerialException as e:
            self.message.emit(f"Error: Failed to write to serial port. {e}")
        finally:
            self.ser = ser


    def update_progress(self, value):
        self.progress_bar.setValue(value)

    def show_message(self, message):
        QMessageBox.information(self, "Message", message)
        self.file_button.setText("Select File")
        self.progress_bar.setValue(0)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    main_win = MainWindow()
    main_win.show()
    sys.exit(app.exec())