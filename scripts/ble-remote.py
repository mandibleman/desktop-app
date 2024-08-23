import sys

import objc
from CoreBluetooth import (
    CBCentralManager,
    CBCharacteristic,
    CBCharacteristicWriteWithoutResponse,
    CBCharacteristicWriteWithResponse,
    CBManagerStatePoweredOff,
    CBManagerStatePoweredOn,
    CBManagerStateResetting,
    CBManagerStateUnauthorized,
    CBManagerStateUnknown,
    CBManagerStateUnsupported,
    CBPeripheral,
)
from Foundation import NSData, NSLog, NSObject
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

TARGET_DEVICE_NAME = "Sol Reader"
TARGET_CHARACTERISTIC_UUID = "ED0C3501-A3CB-499F-93AD-2ACBAA971D63"


class CentralManagerDelegate(NSObject):
    def init(self):
        self = objc.super(CentralManagerDelegate, self).init()
        if self is None:
            return None
        self.central_manager = CBCentralManager.alloc().initWithDelegate_queue_(self, None)
        self.peripheral = None
        return self

    def centralManagerDidUpdateState_(self, central):
        if central.state() == CBManagerStatePoweredOn:
            NSLog("Bluetooth is Powered On")
            self.central_manager.scanForPeripheralsWithServices_options_(None, None)
        elif central.state() == CBManagerStatePoweredOff:
            NSLog("Bluetooth is Powered Off")
        elif central.state() == CBManagerStateUnsupported:
            NSLog("Bluetooth is Unsupported")
        elif central.state() == CBManagerStateUnauthorized:
            NSLog("Bluetooth is Unauthorized")
        elif central.state() == CBManagerStateResetting:
            NSLog("Bluetooth is Resetting")
        elif central.state() == CBManagerStateUnknown:
            NSLog("Bluetooth state is Unknown")

    def centralManager_didDiscoverPeripheral_advertisementData_RSSI_(
        self, central, peripheral, advertisementData, RSSI
    ):
        local_name = advertisementData.get("kCBAdvDataLocalName")
        if local_name == TARGET_DEVICE_NAME:
            NSLog(f"Discovered {TARGET_DEVICE_NAME}")
            self.peripheral = peripheral
            self.central_manager.stopScan()
            self.central_manager.connectPeripheral_options_(peripheral, None)

    def centralManager_didConnectPeripheral_(self, central, peripheral):
        NSLog(f"Connected to {TARGET_DEVICE_NAME}")
        self.peripheral.setDelegate_(self)
        self.peripheral.discoverServices_(None)

    def peripheral_didDiscoverServices_(self, peripheral, error):
        for service in peripheral.services():
            NSLog(f"Discovered service: {service.UUID()}")
            peripheral.discoverCharacteristics_forService_(None, service)

    def peripheral_didDiscoverCharacteristicsForService_error_(self, peripheral, service, error):
        for characteristic in service.characteristics():
            NSLog(f"Discovered characteristic: {characteristic.UUID()}")
            if str(characteristic.UUID()) == TARGET_CHARACTERISTIC_UUID:
                self.target_characteristic = characteristic

    def send_command(self, command):
        if hasattr(self, "target_characteristic"):
            data = NSData.dataWithBytes_length_(bytes.fromhex(command), len(command) // 2)
            self.peripheral.writeValue_forCharacteristic_type_(
                data, self.target_characteristic, CBCharacteristicWriteWithResponse
            )


class RemoteControlWindow(QMainWindow):
    sendCommandSignal = Signal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Remote Control")
        self.setGeometry(100, 100, 300, 400)

        self.initUI()
        self.initBluetooth()

    def initUI(self):
        main_layout = QVBoxLayout()

        self.status_label = QLabel("Connecting...", self)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        main_layout.addWidget(self.status_label)

        self.button_up = QPushButton("▲", self)
        self.button_up.clicked.connect(lambda: self.send_command("fe"))
        main_layout.addWidget(self.button_up, alignment=Qt.AlignmentFlag.AlignCenter)

        h_layout = QHBoxLayout()
        self.button_left = QPushButton("◀", self)
        self.button_left.clicked.connect(lambda: self.send_command("fb"))
        h_layout.addWidget(self.button_left)

        self.button_center = QPushButton("●", self)
        self.button_center.clicked.connect(lambda: self.send_command("ef"))
        h_layout.addWidget(self.button_center)

        self.button_right = QPushButton("▶", self)
        self.button_right.clicked.connect(lambda: self.send_command("fd"))
        h_layout.addWidget(self.button_right)

        main_layout.addLayout(h_layout)

        self.button_down = QPushButton("▼", self)
        self.button_down.clicked.connect(lambda: self.send_command("f7"))
        main_layout.addWidget(self.button_down, alignment=Qt.AlignmentFlag.AlignCenter)

        central_widget = QWidget()
        central_widget.setLayout(main_layout)
        self.setCentralWidget(central_widget)

    def initBluetooth(self):
        self.delegate = CentralManagerDelegate.alloc().init()
        self.sendCommandSignal.connect(self.send_command_to_delegate)

    def send_command_to_delegate(self, command):
        self.delegate.send_command(command)

    def send_command(self, command):
        self.sendCommandSignal.emit(command)

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Up:
            self.send_command("fe")
        elif key == Qt.Key.Key_Down:
            self.send_command("f7")
        elif key == Qt.Key.Key_Left:
            self.send_command("fb")
        elif key == Qt.Key.Key_Right:
            self.send_command("fd")
        elif key == Qt.Key.Key_Enter or key == Qt.Key.Key_Return:
            self.send_command("ef")
        else:
            text = event.text()
            if text:
                self.send_command(text.encode("utf-8").hex())


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = RemoteControlWindow()
    window.show()
    sys.exit(app.exec())
