import logging
import platform

datefmt = "%s"
if platform.system() == "Windows":
    # Windows doesn't support %s in strftime
    datefmt = "%H:%M:%S"


class ColoredFormatter(logging.Formatter):
    format_dict = {
        logging.DEBUG: (
            "\033[35m%(asctime)s.%(msecs)03d \033[34m[%(filename)24s:%(lineno)-04d] \033[94mD:"
            " %(message)s\033[0m"
        ),
        logging.INFO: (
            "\033[35m%(asctime)s.%(msecs)03d \033[34m[%(filename)24s:%(lineno)-04d] \033[92mI:"
            " %(message)s\033[0m"
        ),
        logging.WARNING: (
            "\033[35m%(asctime)s.%(msecs)03d \033[34m[%(filename)24s:%(lineno)-04d] \033[93mW:"
            " %(message)s\033[0m"
        ),
        logging.ERROR: (
            "\033[35m%(asctime)s.%(msecs)03d \033[34m[%(filename)24s:%(lineno)-04d] \033[91mE:"
            " %(message)s\033[0m"
        ),
    }

    def format(self, record):
        log_fmt = self.format_dict.get(record.levelno)
        formatter = logging.Formatter(fmt=log_fmt, datefmt=datefmt)
        return formatter.format(record)


def setup_logging():
    logger = logging.getLogger()

    # Remove any existing handlers
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
    console_handler = logging.StreamHandler()

    console_handler.setFormatter(ColoredFormatter())

    logger.addHandler(console_handler)

    return logger
