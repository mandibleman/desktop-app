import logging
import threading
from queue import Empty, Queue
from typing import Optional

import serial

logger = logging.getLogger(__name__)


class Commander:
    """Helper class for sending serial commands and reading responses"""

    ser: serial.Serial = None
    running = threading.Event()
    reading_thread = None
    read_buffer = Queue()
    is_awaiting_response = threading.Event()
    continue_running = threading.Event()
    async_message_callback: callable = None
    disconnect_callback: callable = None
    write_lock = threading.Lock()

    def __init__(self, async_message_callback: callable = None, disconnect_callback: callable = None):
        """
        :param async_message_callback: A callback function that will be called when an unexpected message is received
        :param disconnect_callback: A callback function that will be called when the serial port is disconnected
        """
        self.async_message_callback = async_message_callback
        self.disconnect_callback = disconnect_callback

    def start(self, ser: serial.Serial):
        self.ser = ser
        self.running.set()
        self.continue_running.set()
        self.reading_thread = threading.Thread(target=self._read_serial_loop, daemon=True)
        self.reading_thread.start()

    def stop(self):
        self.running.clear()
        self.ser.close()
        if self.reading_thread:
            self.reading_thread.join()

    def _read_serial_loop(self):
        while self.running.is_set() and self.ser is not None and self.ser.is_open:
            try:
                raw = self.ser.readline()
                line = raw.decode().strip()
            except (serial.SerialException, TypeError):
                logger.debug("Serial port disconnected")
                try:
                    # May already be closed
                    self.ser.close()
                except:
                    pass
                self.ser = None
                break
            except UnicodeDecodeError as e:
                logger.error(f"Commander decode error: {e}")
                logger.error(f"Bytes: {raw}")
                continue
            if line:
                if self.is_awaiting_response.is_set():
                    logger.debug(f"Client <-: {line} (buffered)")
                    self.read_buffer.put(line)
                    self.is_awaiting_response.clear()
                    self.continue_running.wait()
                elif self.async_message_callback:
                    logger.debug(f"Client <-: {line} (async)")
                    self.async_message_callback(line)
                else:
                    logger.debug(f"Client <-: {line}")
        # If the user didn't initiate the shutdown, call the disconnect callback
        if self.running.is_set():
            self.running.clear()
            if self.disconnect_callback:
                self.disconnect_callback()
        logger.debug("Serial loop exiting")

    def _clear_read_buffer(self):
        try:
            while True:
                self.read_buffer.get_nowait()
        except Empty:
            pass

    def _await_response(self, timeout=0.2) -> str:
        if self.ser is None or not self.ser.is_open:
            return ""
        try:
            response = self.read_buffer.get(timeout=timeout)
            return response
        except Empty:
            logger.warn("Timed out waiting for response")
            return ""

    def await_response(self, timeout=1) -> str:
        if self.ser is None or not self.ser.is_open:
            return ""
        self.is_awaiting_response.set()
        resp = self._await_response(timeout=timeout)
        return resp

    def write(self, command):
        if self.ser is None or not self.ser.is_open:
            return
        logger.debug(f"Client ->: {command}")
        out = (command + "\n").encode()
        self.ser.write(out)

    def write_with_response(self, command, timeout=1, pause_after=False) -> Optional[str]:
        if self.ser is None or not self.ser.is_open:
            logger.warn(f"Serial port not open, can't write {command}")
            return None
        with self.write_lock:
            self._clear_read_buffer()
            self.is_awaiting_response.set()
            if pause_after:
                self.continue_running.clear()
            self.write(command)
            resp = self._await_response(timeout=timeout)
            if not resp.lower().startswith(command.split(" ")[0].lower()):
                logger.warn(f"Unexpected response to command '{command}': '{resp}'")
                self.continue_running.set()
                return None
            return resp[len(command) + 1 :]

    def write_with_ack(self, command, timeout=1, pause_after=False) -> bool:
        resp = self.write_with_response(command, timeout=timeout, pause_after=pause_after)
        return resp == ""

    def unpause(self):
        self.continue_running.set()
