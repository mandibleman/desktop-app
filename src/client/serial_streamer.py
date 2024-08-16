import logging
import queue
import re
import threading
import time
import typing
from pathlib import Path

import serial

logger = logging.getLogger(__name__)


class SerialStreamer:
    def __init__(self):
        self.line_queue = queue.Queue()
        self.expecting = threading.Event()
        self.ser = None
        self.serial_log = None
        self.control_ser = None

    def set_log_output_dir(self, output_dir: Path):
        logger.info(f"Setting serial log output dir to: {output_dir}")
        self.serial_log = open(output_dir / "serial.log", "a+")

    def _read_loop(self):
        logging.debug("_read_loop thread starting")
        while self.ser is not None and self.ser.is_open:
            try:
                line = self.ser.readline().decode("utf-8", errors="replace").strip()
                if self.serial_log is not None:
                    clean_line = self.remove_ansi_codes(line)
                    self.serial_log.write(clean_line + "\n")
                    self.serial_log.flush()
            # `AttributeError` is from a windows-specific bug in pyserial:
            # Exception in thread Thread-6 (_read_loop):
            # Traceback (most recent call last):
            # File "C:\Users\Sol\AppData\Local\Programs\Python\Python312\Lib\threading.py", line 1073, in _bootstrap_inner
            #     self.run()
            # File "C:\Users\Sol\AppData\Local\Programs\Python\Python312\Lib\threading.py", line 1010, in run
            #     self._target(*self._args, **self._kwargs)
            # File "C:\Users\Sol\Developer\tester-gui\src\tester\serial_streamer.py", line 29, in _read_loop
            #     line = self.ser.readline().decode("utf-8", errors="replace").strip()
            #         ^^^^^^^^^^^^^^^^^^^
            # File "C:\Users\Sol\Developer\tester-gui\venv\Lib\site-packages\serial\serialwin32.py", line 271, in read
            #     win32.ResetEvent(self._overlapped_read.hEvent)
            #                     ^^^^^^^^^^^^^^^^^^^^^^^^^^^^
            # AttributeError: 'NoneType' object has no attribute 'hEvent'
            except (serial.SerialException, TypeError, AttributeError) as e:
                logger.debug(f"Serial port disconnected {e}")
                break
            except UnicodeEncodeError as e:
                # Probably garbage data
                logger.debug(f"UnicodeEncodeError {e}")
                continue
            if line:
                # Only log when we're expecting something
                if self.expecting.is_set():
                    logger.debug(f"DUT: {line}")
                self.line_queue.put(line)
        self.ser = None
        logging.debug("_read_loop thread exiting")

    def expect(self, patterns: list[str] | str, timeout=30) -> typing.Optional[re.Match] | None:
        if not isinstance(patterns, list):
            # Ensure patterns is a list
            patterns = [patterns]
        self.expecting.set()

        start_time = time.time()
        while time.time() - start_time < timeout:
            try:
                line = self.line_queue.get(timeout=timeout - (time.time() - start_time))
                for pattern in patterns:
                    match = re.search(pattern, line)
                    if match:
                        self.expecting.clear()
                        return match
            except queue.Empty:
                break
        self.expecting.clear()
        return None

    def clear(self):
        while not self.line_queue.empty():
            self.line_queue.get_nowait()

    def start(
        self,
        port,
        baudrate=115200,
        control_port=None,
    ):
        logger.debug(f"Starting SerialStreamer for port: {port}")
        self.port = port
        self.baudrate = baudrate
        self.ser = serial.Serial(self.port, self.baudrate)
        threading.Thread(target=self._read_loop, daemon=True).start()
        if control_port is not None:
            self.control_ser = serial.Serial(control_port, 115200)

    def stop(self):
        logger.debug("Stopping SerialStreamer")
        if self.ser is not None:
            self.ser.close()
            self.ser = None
        if self.serial_log is not None and not self.serial_log.closed:
            self.serial_log.close()

    @staticmethod
    def remove_ansi_codes(line: str) -> str:
        ansi_escape = re.compile(r"\x1B\[[0-?]*[ -/]*[@-~]")
        return ansi_escape.sub("", line)

    def send_command(self, command: str):
        if self.control_ser is not None:
            logger.debug(f"Sending command to DUT: {command}")
            self.control_ser.write((command + "\n").encode())
        elif self.ser is not None:
            logger.debug(f"Sending command to DUT: {command}")
            self.ser.write((command + "\n").encode())
        else:
            logger.warning(f"Tried to send {command} to DUT but serial port closed")
