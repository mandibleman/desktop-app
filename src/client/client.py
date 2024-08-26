import hashlib
import logging
import os
import threading
import time
from dataclasses import dataclass
from enum import Enum
from io import FileIO
from typing import Optional

import serial
from PySide6.QtCore import QObject, Signal, Slot

from src.assets import resource_path
from src.client import firmware
from src.client.commander import Commander
from src.client.ports import wait_for_solreader_control_port, wait_for_usb_jtag_port
from src.permissions import check_device_permissions, request_serial_permissions

logger = logging.getLogger(__name__)


@dataclass
class ClientState:
    class State(Enum):
        DISCONNECTED = 0
        SEARCHING = 1
        NOT_FOUND = 2
        CONNECTED = 3
        UPDATING_FIRMWARE = 4
        TRANSFERRING_BOOK = 5
        GETTING_FILE = 6

        def connected(self):
            return self in [self.CONNECTED, self.UPDATING_FIRMWARE, self.TRANSFERRING_BOOK, self.GETTING_FILE]

    state: State = State.DISCONNECTED
    progress: int = 0


class Client(QObject):
    state = ClientState.State.DISCONNECTED
    update_state = Signal(ClientState)
    update_mirror_bytes = Signal(bytes)

    ser: serial.Serial = None
    baudrate: int = 115200
    timeout: int = 1
    firmware_version: str = ""
    serial_number: str = ""

    commander: Commander = None
    port_override: Optional[str] = None
    running = threading.Event()
    condition = threading.Condition()
    mirroring = False
    command_lock = threading.Lock()

    def __init__(self, port_override: Optional[str] = None):
        super().__init__()
        self.commander = Commander(
            self._handle_async_message, lambda: self._set_state(ClientState.State.DISCONNECTED)
        )
        self.port_override = port_override

    def start(self):
        self.ser = None
        self._set_state(ClientState.State.SEARCHING)
        if self.port_override is None:
            port = wait_for_solreader_control_port(timeout=5)
        else:
            logger.info(f"Using port override: {self.port_override}")
            port = self.port_override
        if port is None:
            logger.error("Failed to find Sol Reader")
            self._set_state(ClientState.State.NOT_FOUND)
            return
        logger.info("Found Sol Reader on port: " + port)
        if not check_device_permissions(port):
            logger.warn("Tester port does not have serial port permissions, requesting permissions")
            request_serial_permissions()
            time.sleep(1)

        try:
            self.ser = serial.Serial(port, self.baudrate, timeout=self.timeout, rtscts=False, dsrdtr=False)
        except serial.SerialException as e:
            logger.error(f"Exception opening port {e}")
            self._set_state(ClientState.State.NOT_FOUND)
            return

        self.commander.start(self.ser)

        if self.connected():
            self._set_state(ClientState.State.CONNECTED)
        else:
            self._set_state(ClientState.State.NOT_FOUND)

    @Slot()
    def run(self):
        self.running.set()
        self.start()

        while self.running.is_set():
            with self.condition:
                # Wait for up to 10s or until there's a state change
                if self.state.connected():
                    self.condition.wait(timeout=10)

                if not self.running.is_set():
                    break

                if self.state == ClientState.State.CONNECTED:
                    pass
                    # # Ping periodically every 10s but only if mirroring is not enabled
                    # if not self.mirroring:
                    #     success = self.get_connect()
                    #     if not success:
                    #         logger.error("Failed to ping device")
                    #         self.stop()
                elif self.state in [ClientState.State.DISCONNECTED, ClientState.State.NOT_FOUND]:
                    self.start()

        logger.debug("Exiting Client thread")
        # Kill the thread
        self.thread().exit()

    def stop(self, shutdown=False):
        self.commander.stop()
        if self.ser is not None:
            self.ser.close()
        self._set_state(ClientState.State.DISCONNECTED)
        if shutdown:
            self.running.clear()

    def connected(self):
        if self.ser is not None and self.ser.is_open:
            return True
        else:
            return False

    @Slot()
    def update_firmware(self) -> bool:
        logger.info("Updating Firmware")
        self._set_state(ClientState.State.UPDATING_FIRMWARE)

        self.program()

        # Wait for jtag port
        port = wait_for_usb_jtag_port()
        if port is None:
            logger.error("Tester JTAG not found during firmware update")
            self._set_state(ClientState.State.NOT_FOUND)
            return

        firmware_zip = ""
        firmware_zip = firmware.find_firmware_in_dir(resource_path(["assets", "glasses-firmware"]))

        def on_firmware_version(version: str):
            logger.debug(f"Updating firmware version to {version}")

        def on_firmware_progress(progress: int):
            logger.debug(f"Updating firmware progress to {progress}%")
            self.update_state.emit(ClientState(state=ClientState.State.UPDATING_FIRMWARE, progress=progress))

        return firmware.flash_firmware(
            port,
            firmware_zip,
            "embedded-app",
            version_callback=on_firmware_version,
            progress_callback=on_firmware_progress,
            check_version=True,
        )

    @Slot(ClientState.State)
    def _set_state(self, state: ClientState.State):
        if state == self.state:
            logger.debug(f"Ignoring state change {state}")
            return
        logger.debug(f"Client state: {state}")
        self.state = state
        self.update_state.emit(ClientState(state=state))
        with self.condition:
            self.condition.notify_all()

    def _command_lock(func):
        from functools import wraps

        @wraps(func)
        def wrapper(self, *args, **kwargs):
            with self.command_lock:
                if self.state != ClientState.State.CONNECTED:
                    logger.error("Client is not connected")
                    return False

                return func(self, *args, **kwargs)

        return wrapper

    @_command_lock
    def _handle_async_message(self, message: str):
        """Handle messages that are not responses to commands. NOTE: this should not write back to the serial port or you will get timeouts."""
        if message.startswith("FRAME"):
            size = int(message.split(" ")[1])
            bytes = self.ser.read(size)
            logger.info(f"Received {len(bytes)} byte frame buffer")
            self.update_mirror_bytes.emit(bytes)

    @_command_lock
    def get_battery(self) -> tuple[float, float]:
        response = self.commander.write_with_response("BATT")
        # L:%.2f R:%.2f
        if response == "":
            return (0.0, 0.0)
        parts = response.split(" ")
        if len(parts) != 2:
            return (0.0, 0.0)
        return (float(parts[0].split(":")[1]), float(parts[1].split(":")[1]))

    @_command_lock
    def get_bootreason(self) -> str:
        return self.commander.write_with_response("BOOTREASON", timeout=3)

    @_command_lock
    def get_connect(self) -> bool:
        return self.commander.write_with_ack("CONNECT", timeout=3)

    @_command_lock
    def set_mirror(self, enable: bool) -> bool:
        resp = self.commander.write_with_ack(f"MIRROR {'1' if enable else '0'}")
        if resp is True:
            self.mirroring = enable
        return resp

    @_command_lock
    def get_mirror(self) -> bool:
        response = self.commander.write_with_response("MIRROR", timeout=3)
        if response == "":
            return False
        self.mirroring = bool(int(response))
        return self.mirroring

    @_command_lock
    def get_screenshot(self) -> bytes:
        resp = self.commander.write_with_response("SCREENSHOT", pause_after=True)
        if resp is None:
            return b""
        num_bytes = int(resp)
        logger.debug(f"Screenshot size: {num_bytes}")
        data = b""
        while len(data) < num_bytes:
            data += self.ser.read(num_bytes - len(data))
        self.commander.unpause()
        return data

    @_command_lock
    def remote_up(self) -> bool:
        return self.commander.write_with_ack("UP")

    @_command_lock
    def remote_down(self) -> bool:
        return self.commander.write_with_ack("DOWN")

    @_command_lock
    def remote_left(self) -> bool:
        return self.commander.write_with_ack("LEFT")

    @_command_lock
    def remote_right(self) -> bool:
        return self.commander.write_with_ack("RIGHT")

    @_command_lock
    def remote_enter(self) -> bool:
        return self.commander.write_with_ack("ENTER")

    @_command_lock
    def remote_back(self) -> bool:
        return self.commander.write_with_ack("BACK")

    @_command_lock
    def remote_unpair(self) -> bool:
        return self.commander.write_with_ack("UNPAIRPT")

    @_command_lock
    def allow_off(self) -> bool:
        return self.commander.write_with_ack("ALLOWOFF")

    @_command_lock
    def sleep_off(self) -> bool:
        return self.commander.write_with_ack("SLEEPOFF")

    @_command_lock
    def program(self) -> bool:
        # Tester immediately disconnects and reboots so we don't expect an ack
        self.commander.write("PROGRAM")
        self.commander.stop()

    @_command_lock
    def restart(self) -> bool:
        resp = self.commander.write_with_ack("RESTART")
        self.stop()
        return resp

    @_command_lock
    def get_device_info(self) -> dict[str, str]:
        response = self.commander.write_with_response("DEVICE_INFO", timeout=10)
        # SERIAL_NUMBER,00000000000000;MAC_ADDRESS,34:85:18:8D:22:70;FREE_SPACE,58470400
        if response in [None, ""]:
            return {}
        parts = response.split(";")
        info = {}
        for part in parts:
            key, value = part.split(",")
            info[key] = value
        return info

    @_command_lock
    def get_version(self) -> str:
        return self.commander.write_with_response("VERSION", timeout=3)

    @_command_lock
    def enable_logging(self) -> bool:
        return self.commander.write_with_ack("LOGGING_ON")

    @_command_lock
    def disable_logging(self) -> bool:
        return self.commander.write_with_ack("LOGGING_OFF")

    @_command_lock
    def get_serial_number(self) -> str:
        return self.commander.write_with_response("SERIAL", timeout=3)

    @_command_lock
    def get_usb_power(self) -> bool:
        response = self.commander.write_with_response("USBPWR")
        if response == "":
            return False
        return bool(int(response))

    @_command_lock
    def file_list(self, dir="/") -> list[str]:
        resp = self.commander.write_with_response(f"FILE LS {dir}")
        if resp in ["Error", "", None]:
            return []
        return resp.split(" ")

    @_command_lock
    def file_get(self, filename: str, progress: Optional[callable] = None) -> Optional[bytes]:
        self._set_state(ClientState.State.GETTING_FILE)

        resp = self.commander.write_with_response(f"FILE GET {filename}", timeout=3, pause_after=True)
        if resp is None:
            logger.error("Failed to get initial FILE GET ack")
            return None

        # FILE GET /coredumps/18.coredump 21308 a98114e7a9587ba31217a179338f1f46e2947474841cc70551fee6dfe53f78df\
        logger.debug(f"FILE GET response: {resp}")
        size = int(resp.split(" ")[0])
        sha256 = resp.split(" ")[1]
        logger.debug(f"Downloading {filename} with size {size} and sha256 {sha256}")

        data = b""
        tx_size = 64
        total_read = 0
        hash_sha256 = hashlib.sha256()
        while total_read < size:
            size_to_read = min(tx_size, self.ser.in_waiting)
            # We've gone past the 25 chunks of 1024 bytes
            if (total_read % (1024 * 25)) > ((total_read + size_to_read) % (1024 * 25)):
                size_to_read = 1024 * 25 - (total_read % (1024 * 25))

            chunk = self.ser.read(size_to_read)
            if chunk == b"":
                time.sleep(0.1)
                continue

            total_read += len(chunk)

            if progress is not None:
                progress(int((total_read / size) * 100))

            data += chunk
            hash_sha256.update(chunk)
            if total_read > 0 and (total_read % (1024 * 25)) == 0:
                logger.debug("Sending CONTINUE")
                self.commander.unpause()
                success = self.commander.write_with_ack("CONTINUE", timeout=5, pause_after=True)
                if success is None:
                    logger.error("Failed to get CONTINUE ack")
                    self.commander.write("ERROR")
                    return None

        self.commander.unpause()
        received_sha = hash_sha256.hexdigest()
        logger.debug(f"Received sha256: {received_sha}")

        if received_sha != sha256:
            logger.error(f"Checksum mismatch. received: {received_sha} expected: {sha256}")
            self.commander.write("ERROR")
            return b""

        # FILE GET SUCCESS is never acked
        self.commander.write("FILE GET SUCCESS")

        if self.state == ClientState.State.GETTING_FILE:
            self._set_state(ClientState.State.CONNECTED)

        return data

    def _file_put(self, file_type: str, file: FileIO, progress: Optional[callable] = None) -> bool:
        file_size = os.fstat(file.fileno()).st_size

        hash_sha256 = hashlib.sha256()
        chunk_size = 64
        for chunk in iter(lambda: file.read(chunk_size), b""):
            hash_sha256.update(chunk)
        sha256_digest = hash_sha256.hexdigest()

        # Seek back to the beginning of the file
        file.seek(0)

        resp = self.commander.write_with_ack(f"FILE PUT {file_type} {file_size} {sha256_digest}", timeout=10)
        if resp is False:
            logger.error("Failed to get FILE PUT ack")
            return False

        total_written = 0
        while True:
            chunk = file.read(chunk_size)
            if not chunk:
                break
            # Can happen when quitting during a transfer
            if not self.ser:
                return False
            wrote = self.ser.write(chunk)
            if wrote != len(chunk):
                logger.error(f"Failed to write full chunk. wrote: {wrote} expected: {len(chunk)}")
                # return False

            total_written += len(chunk)

            if progress is not None:
                progress(int((total_written / file_size) * 100))

            if total_written > 0 and (total_written % (1024 * 25)) == 0:
                logger.debug(f"Sent {total_written} bytes, awaiting CONTINUE")
                resp = self.commander.await_response(timeout=15)
                if resp != "CONTINUE":
                    logger.error(f"Expected CONTINUE but got {resp}")
                    return False
                resp = self.commander.write_with_ack("CONTINUE", timeout=5)
                if resp is False:
                    logger.error("Failed to get 2nd CONTINUE ack")
                    return False

        # Wait for file put response
        resp = self.commander.await_response(timeout=15)
        if resp != "FILE PUT SUCCESS":
            logger.error(f"Expected FILE PUT SUCCESS but got {resp}")
            return False
        self.commander.write(resp)

        return True

    def _transfer_book(
        self, uuid: str, json_file: FileIO, epub_file: FileIO, progress: Optional[callable] = None
    ) -> bool:
        self._set_state(ClientState.State.TRANSFERRING_BOOK)

        resp = self.commander.write_with_ack(f"TRANSFER BOOK {uuid}", timeout=5)
        if resp is False:
            logger.error("Failed to get TRANSFER  ack")
            return False

        if progress is not None:
            progress(10)

        json_file_put_success = self._file_put("JSON", json_file)
        if not json_file_put_success:
            logger.error("Failed to put JSON file")
            return False

        if progress is not None:
            progress(20)

        def transfer_progress(file_progress):
            self.update_state.emit(
                ClientState(state=ClientState.State.TRANSFERRING_BOOK, progress=20 + int(file_progress * 0.8))
            )

        epub_file_put_success = self._file_put("EPUB", epub_file, transfer_progress)
        if not epub_file_put_success:
            logger.error("Failed to put EPUB file")
            return False

        resp = self.commander.await_response(timeout=15)
        if resp != "TRANSFER BOOK SUCCESS":
            logger.error(f"Expected TRANSFER BOOK SUCCESS but got {resp}")
            return False

        if self.state == ClientState.State.TRANSFERRING_BOOK:
            self._set_state(ClientState.State.CONNECTED)

        return True

    @_command_lock
    def transfer_book(self, uuid: str, json_file: FileIO, epub_file: FileIO) -> bool:
        def progress(progress):
            self.update_state.emit(ClientState(state=ClientState.State.TRANSFERRING_BOOK, progress=progress))

        return self._transfer_book(uuid, json_file, epub_file, progress)
