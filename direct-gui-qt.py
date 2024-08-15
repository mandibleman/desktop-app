import sys
import serial
import time
import os
import re
import threading
import hashlib
import uuid
from PIL import Image
from PyQt6.QtWidgets import (QApplication, QWidget, QLabel, QLineEdit, QPushButton, 
                             QProgressBar, QVBoxLayout, QHBoxLayout, QFileDialog, QMessageBox, QGraphicsView, QGraphicsScene, QFrame,  QSizePolicy, QStackedWidget)
from PyQt6.QtGui import QImage, QPixmap, QIcon, QFont, QBrush, QDragEnterEvent, QDropEvent
from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtCore import QRectF, QPoint, QSize
from ebooklib import epub
import os
import tempfile
import shutil

import argparse

from file_transfer import FileTransfer, calculate_sha256
from process_epub import process_and_sanitize_epub_content, create_json_from_epub, parse_table_of_contents, regenerate_toc, Book
from connect_usb import CircleWidget, USBConnectionThread
from port_tool import find_control_port

RESTART_SEQUENCE = "RESTART"
DEVICE_INFO_SEQUENCE = "DEVICE_INFO"
MIRROR_COMMAND = "MIRROR"


class DragDropButton(QPushButton):
    file_dropped = pyqtSignal(str)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setAcceptDrops(True)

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
        self.label.setFont(QFont('Beausite Classic', 14))
        self.label.setStyleSheet("color: white; background-color: transparent;")
        layout.addWidget(self.label)
        
        self.setStyleSheet("""
            background-color: #222;
            border-radius: 5px;
        """)


class CustomTitleBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(30)
        
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Background container
        self.background = QWidget()
        self.background.setStyleSheet("""
            background-color: #222;
            border-radius: 5px;
            padding-right: 0px;  /* Add extra space to the right */
            padding-left: 10px;
        """)
        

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
        self.close_button.setStyleSheet("""
            QPushButton {
                background-color: #222;
                color: white;
                border-radius: 5px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #FF0000;
            }
        """)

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

def wait_for_bytes_with_timeout(ser, num_bytes, timeout):
    start_time = time.time()
    while (time.time() - start_time) < timeout:
        if ser.in_waiting >= num_bytes:
            return True
        time.sleep(0.02)
    return False

def resource_path(relative_path):
    """ Get absolute path to resource, works for dev and for PyInstaller """
    try:
        # PyInstaller creates a temp folder and stores path in _MEIPASS
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")

    return os.path.join(base_path, relative_path)


class ClickableLogoLabel(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.click_count = 0
        self.last_click_time = 0
        self.click_timer = QTimer(self)
        self.click_timer.timeout.connect(self.reset_click_count)
        self.click_timer.setSingleShot(True)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            current_time = event.timestamp()
            if current_time - self.last_click_time <= 3000:  # 3 seconds
                self.click_count += 1
                if self.click_count == 4:
                    self.click_count = 0
                    self.toggle_debug_and_reload()
            else:
                self.click_count = 1

            self.last_click_time = current_time
            self.click_timer.start(3000)  # Reset after 3 seconds of inactivity

        super().mousePressEvent(event)

    def reset_click_count(self):
        self.click_count = 0

    def toggle_debug_and_reload(self):
        # Assuming self.window() returns the Main window
        main_window = self.window()
        if hasattr(main_window, 'debug'):
            main_window.debug = not main_window.debug
            main_window.reload()  # Assuming there's a reload method
        else:
            print("Debug attribute not found in Main window")


class FileUploader(QThread):
    progress_signal = pyqtSignal(int)
    message = pyqtSignal(str)

    def __init__(self, progress_callback, usb_connection, file_path):
        super().__init__()
        self.port = find_control_port()
        self.baudrate = 921600
        self.usb_connection = usb_connection
        self.file_path = file_path
        self.progress_callback = progress_callback
        self.progress_signal.connect(progress_callback)
        temp_file = tempfile.NamedTemporaryFile(delete=False)
        self.json_path = temp_file.name
        temp_file.close()
        temp_file = tempfile.NamedTemporaryFile(delete=False)
        self.epub_path = temp_file.name
        temp_file.close()
        self.default_timeout = 15

    def wait_for_bytes_with_timeout_threaded(self, ser, num_bytes, timeout):
        start_time = time.time()
        while (time.time() - start_time) < timeout:
            if ser.in_waiting >= num_bytes:
                return True
            QThread.msleep(2)
        return False


    def serial_wait(self):
        QThread.msleep(2)

    def extract_size_remaining(self, data_string):
        # Regular expression pattern to find the number after FREE_SPACE
        pattern = r'FREE_SPACE,(\d+)'
        match = re.search(pattern, data_string)
        if match:
            return int(match.group(1))
        else:
            raise ValueError("FREE_SPACE not found in the string:  " + data_string)

    def run(self):
        # when we start, stop checking the USB connection
        # when we are done, start checking the USB connection again
        self.usb_connection.set_check_connection(False)
        try:
            ser = serial.Serial(self.port, self.baudrate, timeout=1)
        except serial.SerialException as e:
            self.message.emit(f"Error: Could not open serial port {self.port}. {e}")
            self.usb_connection.set_check_connection(True)
            return

        if not os.path.isfile(self.file_path):
            self.message.emit(f"Error: File {self.file_path} does not exist.")
            ser.close()
            self.usb_connection.set_check_connection(True)
            return

        file_name = os.path.basename(self.file_path)
        try:
            with open(self.file_path, 'rb') as file:
                file_content = file.read()
        except IOError as e:
            self.message.emit(f"Error: Could not read file {self.file_path}. {e}")
            ser.close()
            self.usb_connection.set_check_connection(True)
            return

        try:
            book = epub.read_epub(self.file_path)
        except Exception as e:
            self.message.emit(f"Error: Could not read EPUB file")
            ser.close()
            self.usb_connection.set_check_connection(True)
            return
        
        # Create a Book object to hold the toc.
        sample_book = Book(uuid.uuid4())
        parse_table_of_contents(sample_book, book)

        # Process and sanitize the EPUB content
        process_and_sanitize_epub_content(book)

        regenerate_toc(sample_book, book)

        # Write the processed EPUB to the output file
        epub.write_epub(self.epub_path, book)

        book_id = create_json_from_epub(self.file_path, self.json_path, os.path.getsize(self.epub_path), calculate_sha256(self.epub_path))
     
        file_size = len(file_content)

        try:
            ser.write((DEVICE_INFO_SEQUENCE + '\n').encode('utf-8'))
            if not self.wait_for_bytes_with_timeout_threaded(ser, len(DEVICE_INFO_SEQUENCE), self.default_timeout):
                self.message.emit("Error: Failed to get device info.")
                self.usb_connection.set_check_connection(True)
                return
            response = ser.readline()
            response_str = response.decode('utf-8').strip()
            # Got the command successfully, so now read out the device info.
            if response_str.startswith(DEVICE_INFO_SEQUENCE):
                device_info = response_str.split(' ', 1)[1]
            else:
                self.message.emit("Error: Failed to get device info.")
            free_space = self.extract_size_remaining(device_info)
            # leave a 250k bytes as buffer on the device
            if file_size > (free_space - 250000):
                self.message.emit("Error: Not enough space on device to upload file.")
                print ("Not enough space on device to upload file.")
                return
        except serial.SerialException as e:
            self.message.emit(f"Error: Failed to write to serial port. {e}")
            self.usb_connection.set_check_connection(True)
            return

        try:
            transferer = FileTransfer(progress_signal=self.progress_signal, timeout=3, incomingSerial=ser)
            success = transferer.handle_transfer_book(book_id, self.json_path, self.epub_path)
            # clean up temp files
            os.remove(self.json_path)
            os.remove(self.epub_path)
            if success:
                self.message.emit("Success!")
            else:
                self.message.emit("Error: Failed to upload file.")
        except serial.SerialException as e:
            print ("Failed to upload file due to serial write error.")
            self.message.emit(f"Error: Failed to write to serial port. {e}")
            self.usb_connection.set_check_connection(True)
        finally:
            self.usb_connection.set_check_connection(True)
            try:
                ser.write((RESTART_SEQUENCE + '\n').encode('utf-8'))
                if not self.wait_for_bytes_with_timeout_threaded(ser, len(RESTART_SEQUENCE), self.default_timeout):
                    self.message.emit("Error: Failed to restart and timed out on response.")
                    ser.close()
                    return
                response = ser.readline()
                # Decode the response to a string
                response_str = response.decode('utf-8').strip()
                if not response_str.startswith(RESTART_SEQUENCE):
                    self.message.emit("Error: Failed to restart.")
                ser.close()
            except serial.SerialException as e:
                return
        
        self.usb_connection.set_check_connection(True)

class MainWindow(QWidget):
    message = pyqtSignal(str)
    def __init__(self, debug=False):
        super().__init__()

        self.default_width = 300
        self.default_height = 400
        self.debug_buttons_height = 120
        self.debug_mirror_height = 350
        # Set fixed sizes for both states
        self.size_without_debug = QSize(self.default_width, self.default_height)
        self.size_with_debug = QSize(self.default_width, self.default_height + self.debug_buttons_height)
        self.size_with_debug_and_mirror = QSize(self.default_width, self.default_height + self.debug_buttons_height + self.debug_mirror_height)

        # Set initial size and make window non-resizable
        self.setFixedSize(self.size_without_debug)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.MSWindowsFixedSizeDialogHint)

        self.debug = debug
        self.usb_thread = USBConnectionThread()
        self.init_ui()
        self.usb_thread.usb_status_changed.connect(self.circle_widget.update_usb_status)
        self.usb_thread.connection_status_changed.connect(self.circle_widget.update_connection_status)
        self.usb_thread.start()

    # The following two methods are to support the MIRROR funcitonality
    def initTimer(self):
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.updateImage)
        self.timer.start(100)  # Check every 100 milliseconds

    def updateImage(self):
        try:
            # if there's nothing coming across the wire, wait until next refresh from initTimer
            if (self.ser.in_waiting == 0):
                return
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
                # if not wait_for_bytes_with_timeout(self.ser, chunk_size, 10):
                #     break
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
        except:
            self.stacked_widget.setHidden(True)
            self.usb_thread.set_check_connection(True)
            self.reload()


    def reload(self):
        # Unhide the debug buttons if debug mode is enabled
        self.restart_button.setHidden(not self.debug)
        self.get_device_info_button.setHidden(not self.debug)
        self.mirror_button.setHidden(not self.debug)

        if self.debug:
            if not self.stacked_widget.isHidden():
                self.setFixedSize(self.size_with_debug_and_mirror)
            else:
                self.setFixedSize(self.size_with_debug)
        else:
            self.setFixedSize(self.size_without_debug)

        self.update()

    def init_ui(self):
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

       # Create the custom frame
        frame = QFrame(self)
        frame.setStyleSheet("background-color: #222; border-radius: 10px;")
        self.frame_layout = QVBoxLayout(frame)
        self.frame_layout.setContentsMargins(0,0,0,0)
        
        self.frame_layout.setSpacing(0)  # Eliminate spacing

        # Add custom title bar
        title_bar = CustomTitleBar(self)
        self.frame_layout.addWidget(title_bar)

        # Create a QGraphicsView with a QGraphicsScene for background texture
        view = QGraphicsView()
        view.setGeometry(0, 0, self.default_width-50, self.default_height-50) # + self.debug_buttons_height + self.debug_mirror_height)
        scene = QGraphicsScene(self)
        scene.setSceneRect(QRectF(0, 0, self.default_width-50, self.default_height-50)) # + self.debug_buttons_height + self.debug_mirror_height))

        # Set the wood texture as background using QGraphicsScene
        texture_path = resource_path(os.path.join('images', 'stone_texture.jpeg'))
        pixmap = QPixmap(texture_path)
        brush = QBrush(pixmap)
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

        self.logo_label = ClickableLogoLabel()

        image_path = resource_path(os.path.join('images', 'sol-logo.png'))
        pixmap = QPixmap(image_path)

        if pixmap.isNull():
            print("Failed to load image")
        else:
            self.logo_label.setPixmap(pixmap.scaled(100, 100, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        
        self.logo_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self.file_button = DragDropButton("Select File\nor Drag and Drop")

        # Set the style sheet
        self.file_button.setStyleSheet("""
            QPushButton {
                color: white;  /* Normal text color */
            }
            QPushButton:disabled {
                color: grey;  /* Disabled text color */
            }
        """)

        self.file_button.clicked.connect(self.select_file)
        self.file_button.file_dropped.connect(self.select_file) 
        self.file_button.setFixedHeight(75)  # Set the height to 75 pixels
        # Disable the button initially
        # It's only enabled after the USB connection is established
        self.file_button.setEnabled(False)

        self.usb_thread.connection_status_changed.connect(self.update_button_state)
        
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setOrientation(Qt.Orientation.Horizontal)
        self.progress_bar.setMinimum(0)
        self.progress_bar.setMaximum(100)
        self.progress_bar.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self.restart_button = QPushButton("Restart Sol Reader")
        self.restart_button.clicked.connect(self.restart_device)
        self.restart_button.setHidden(not self.debug)

        self.get_device_info_button = QPushButton("Device Info")
        self.get_device_info_button.clicked.connect(self.device_info)
        self.get_device_info_button.setHidden(not self.debug)

        self.mirror_button = QPushButton("Mirror")
        self.mirror_button.clicked.connect(self.toggle_mirror)
        self.mirror_button.setHidden(not self.debug)

        # Create the stacked widget
        self.stacked_widget = QStackedWidget()
        self.mirror_label = QLabel()
        self.mirror_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self.device_info_entry = QLabel("   ")
        self.device_info_entry.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        # Add the widgets to the stacked widget
        self.stacked_widget.addWidget(self.device_info_entry)
        self.stacked_widget.addWidget(self.mirror_label)
        self.stacked_widget.setHidden(True)

        self.layout.addWidget(self.logo_label)
        self.layout.addWidget(self.file_button)
        self.layout.addWidget(self.progress_bar)
        self.circle_widget = CircleWidget()
       
        self.layout.addWidget(self.circle_widget)
        
        self.layout.addWidget(self.restart_button)
        self.layout.addWidget(self.get_device_info_button)
        self.layout.addWidget(self.mirror_button)
        self.layout.addWidget(self.stacked_widget)
        self.setLayout(self.frame_layout)

        # Set the stylesheet for dark theme
        self.setStyleSheet("""
                           /*
            QWidget {
                background-color: #2c2c2c;
                color: #ffffff;
                font-family: Arial;
                font-size: 14px;
            }*/
            /*QLabel {
                background-color: #3b3b3b;
                padding: 8px;
                border-radius: 4px;
            }*/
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
        """)

        self.layout.update()
        self.setFocus()

    def update_button_state(self, status):
        # Enable the button only when USB is connected (status == 2)
        self.file_button.setEnabled(status == 2)

    def handle_file(self, file_path):
        file_name = os.path.basename(file_path)
        self.file_button.setText(f"Uploading File\n{file_name}")

        # Set the filename as the button's description (appears below the main text)
        self.file_button.setStyleSheet("QPushButton { text-align: center; }")

        # Mirror has turned off the USB connection, so we need to disbale mirroring
        # before file transfer
        if not self.usb_thread.get_check_connection():
            self.toggle_mirror()

        self.uploader = FileUploader(self.update_progress, self.usb_thread, file_path)
        self.uploader.message.connect(self.show_message)
        self.uploader.start()

    def select_file(self, file_path=None):
        if file_path is None:
            # Existing file dialog code
            file_path, _ = QFileDialog.getOpenFileName(self, "Select File", "", "All Files (*)")
    
        if file_path:
            self.handle_file(file_path)

    def restart_device(self):
        # Make sure the device isn't in mirror mode
        if not self.usb_thread.get_check_connection():
            self.toggle_mirror()
        try:
            ser = serial.Serial(find_control_port(), 921600, timeout=1)
        except serial.SerialException as e:
            self.message.emit(f"Error: Could not open serial port {find_control_port()}. {e}")
            return
        try:
            ser.write((RESTART_SEQUENCE + '\n').encode('utf-8'))
            if not wait_for_bytes_with_timeout(ser, len(RESTART_SEQUENCE), 5):
                self.message.emit("Error: Failed to restart and timed out on response.")
                ser.close()
                return
            response = ser.readline()
            # Decode the response to a string
            response_str = response.decode('utf-8').strip()
            if response_str.startswith(RESTART_SEQUENCE):
                self.message.emit("Success: Restart initiated successfully!")
            else:
                self.message.emit("Error: Failed to restart.")
        except serial.SerialException as e:
            self.message.emit(f"Error: Failed to write to serial port. {e}")
        finally:
            ser.close()

    def device_info(self):
        # Make sure the device isn't in mirror mode
        if not self.usb_thread.get_check_connection():
            self.toggle_mirror()
        self.usb_thread.set_check_connection(False)
        self.stacked_widget.setCurrentIndex(0)
        #self.mirror_label.setHidden(True)
        #self.device_info_entry.setHidden(False)
        try:
            ser = serial.Serial(find_control_port(), 921600, timeout=1)
        except serial.SerialException as e:
            self.message.emit(f"Error: Could not open serial port {find_control_port()}. {e}")
            return
        try:
            ser.write((DEVICE_INFO_SEQUENCE + '\n').encode('utf-8'))
            if not wait_for_bytes_with_timeout(ser, len(DEVICE_INFO_SEQUENCE), 15):
                self.message.emit("Error: Failed to get device info.")
                ser.close()
                return
            response = ser.readline()
            # Decode the response to a string
            response_str = response.decode('utf-8').strip()
            # print ("Got the device ack and it was " + response_str + " with this many bytes " + str(len(response_str)))
            # Got the command successfully, so now read out the device info.
            if response_str.startswith(DEVICE_INFO_SEQUENCE):
                device_info = response_str.split(' ', 1)[1]
                # print ("Read a line and got " + str(len(device_info)) + " bytes" + str(device_info))
                self.message.emit(f"Device Info: {device_info}")
                device_info_display_str = device_info.replace(',', ':\n')
                device_info_display_str = device_info_display_str.replace(';', '\n\n')
                # print(f"Device Info: {device_info}")
                self.device_info_entry.setText(device_info_display_str)
                self.message.emit("Success: Got device info successfully!")

                transferer = FileTransfer(progress_signal=None, timeout=3, incomingSerial=ser)
                temp_file_path = tempfile.NamedTemporaryFile(delete=False)
                success = transferer.handle_file_get("/readables.json", temp_file_path.name)
                print ("Saving off (but immediately deleting for now) readables.json to " + temp_file_path.name)
                print ("Storing a copy in ./readables.json")
                shutil.copy2(temp_file_path.name, "./readables.json")
                os.remove(temp_file_path.name)
                #success = transferer.handle_file_get("/book/8b38b101-e6b4-4491-8219-d5c6e8d3ec8b.epub", "./book.epub")
                if not success:
                    print ("Did not succeed somehow in direct-gui-qt.py")
                    self.message.emit("Error: Failed to get readables.json")
                    ser.close()
                    return
                # print ("Successfully got the file")
                success = transferer.handle_dir_ls("/")
                if not success:
                    print ("Did not succeed in getting directory listing")
                    self.message.emit("Error: Failed to get directory listing")
                    ser.close()
                    return
                print ("Here's the ls: " + success)
            else:
                self.message.emit("Error: Failed to get device info.")
        except serial.SerialException as e:
            self.message.emit(f"Error: Failed to write to serial port. {e}")
        finally:
            ser.close()
            self.stacked_widget.setHidden(False)
            self.usb_thread.set_check_connection(True)
            self.reload()

    def toggle_mirror(self):
        try:
            ser = serial.Serial(find_control_port(), 921600, timeout=1)
        except serial.SerialException as e:
            self.message.emit(f"Error: Could not open serial port {self.port}. {e}")
            return
        try:
            # toggle checking the connection
            self.usb_thread.set_check_connection(not self.usb_thread.get_check_connection())
            ser.write((MIRROR_COMMAND + '\n').encode('utf-8'))
            if not wait_for_bytes_with_timeout(ser, len(MIRROR_COMMAND), 15):
                self.message.emit("Error: Failed to toggle mirror info.")
                ser.close()
                return
            response = ser.readline()

            response_str = response.decode('utf-8').strip()
            # Got the command successfully, so now read out the device info.
            if response_str.startswith(MIRROR_COMMAND):
                # if we turned off the usb connection check, we start the timer
                # to start reading the mirror data
                if not self.usb_thread.get_check_connection():
                    # hide the device info and show the mirror label
                    self.stacked_widget.setHidden(False)
                    self.stacked_widget.setCurrentIndex(1)
                    self.initTimer()
                else:
                    self.stacked_widget.setCurrentIndex(0)
                    self.stacked_widget.setHidden(True)
                    self.timer.stop()

                self.message.emit("Success: Toggled mirror mode!")
            else:
                self.message.emit("Failed to toggle mirror info.")
                self.usb_thread.set_check_connection(not self.usb_thread.get_check_connection())
        except serial.SerialException as e:
            self.message.emit(f"Error: Failed to write to serial port. {e}")
        finally:
            self.ser = ser
            self.reload()


    def update_progress(self, value):
        self.progress_bar.setValue(value)

    def show_message(self, message):
        self.file_button.setText(message + "\n\nSelect Another File")
        self.progress_bar.setValue(0)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument('--debug', action='store_true', help='Enable debug mode')
    args = parser.parse_args()

    app = QApplication(sys.argv)

           # Set the global style sheet for the application
    app.setStyleSheet("""
        QToolTip {
            background-color: #2D2D2D;
            color: white;
            border: 1px solid #767676;
            padding: 2px;
            border-radius:6px;
        }
    """)

    main_win = MainWindow(debug=args.debug)
    main_win.show()
    sys.exit(app.exec())