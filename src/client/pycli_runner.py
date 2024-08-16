import logging
import os
import signal
import sys
import threading

logger = logging.getLogger(__name__)


class ThreadLocalOutput:
    _thread_local_data = threading.local()

    def __init__(self):
        self._thread_local_data.override = False
        # Using pipes here to make this behave similarly to subprocess.PIPE
        self.read_fd, self.write_fd = os.pipe()
        self.write_pipe = os.fdopen(self.write_fd, "w", buffering=1)
        self.read_pipe = os.fdopen(self.read_fd, "r")

    def write(self, s):
        if self._thread_local_data.override:
            self.write_pipe.write(s)
        else:
            sys.__stdout__.write(s)

    def set_override(self, flag):
        self._thread_local_data.override = flag

    def readline(self):
        try:
            return self.read_pipe.readline()
        except ValueError:
            # This happens when the pipe is closed
            return ""

    def read(self, size=-1):
        try:
            return self.read_pipe.read(size)
        except ValueError:
            # This happens when the pipe is closed
            return ""

    def close(self):
        self.write_pipe.close()
        # self.read_pipe.close()

    def flush(self):
        self.write_pipe.flush()
        self.read_pipe.flush()


class PopenLike:
    """Mimics the interface of subprocess.Popen"""

    class CalledProcessError(Exception):
        def __init__(self, returncode, stdout=None, stderr=None):
            self.returncode = returncode
            self.stdout = stdout
            self.stderr = stderr

        def __str__(self):
            if self.returncode and self.returncode < 0:
                try:
                    return "Command died with %r." % (signal.Signals(-self.returncode))
                except ValueError:
                    return "Command died with unknown signal %d." % (-self.returncode)
            else:
                return "Command returned non-zero exit status %d." % (self.returncode)

    def __init__(self, cli: callable):
        self.cli = cli
        self.stdout = ThreadLocalOutput()
        self.stderr = ThreadLocalOutput()
        self._thread = threading.Thread(target=self._run)
        self.returncode = 0
        self.old_argv = sys.argv
        self._thread.start()

    def _run(self):
        self.stdout.set_override(True)
        sys.stdout = self.stdout
        self.stderr.set_override(True)
        sys.stderr = self.stderr
        try:
            self.cli()
        except SystemExit as e:
            logger.debug(f"SystemExit code {e.code}")
            self.returncode = e.code
        except Exception:
            logger.error("Exception in CLI", exc_info=True)
            self.returncode = 1
        finally:
            sys.stdout = sys.__stdout__
            sys.stderr = sys.__stderr__
            self.stdout.set_override(False)
            self.stderr.set_override(False)
            self.stdout.close()
            self.stderr.close()
            sys.argv = self.old_argv

    def communicate(self):
        self._thread.join()
        return self.stdout.read(), self.stderr.read()

    def wait(self):
        self._thread.join()
        return self.returncode

    def check_returncode(self):
        """Raise CalledProcessError if the exit code is non-zero."""
        if self.returncode:
            raise PopenLike.CalledProcessError(self.returncode, self.stdout, self.stderr)


def run_cli(cli: callable) -> PopenLike:
    """Run Python CLI in a separate thread and capture stdout/stderr"""
    return PopenLike(cli)
