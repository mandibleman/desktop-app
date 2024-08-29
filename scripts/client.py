import argparse
import logging
import pathlib

from src.client.client import Client, ClientState

logger = logging.getLogger(__name__)


def main():
    log_levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

    parser = argparse.ArgumentParser(description="Client operations")
    parser.add_argument("--log-level", choices=log_levels, default="ERROR", help="Set the log level")

    subparsers = parser.add_subparsers(dest="action", required=True, help="Action to perform")

    parser_file_list = subparsers.add_parser("ls", help="List files in a directory")
    parser_file_list.add_argument("directory", help="Directory to list files from")

    parser_file_get = subparsers.add_parser("get", help="Copy a file from the glasses")
    parser_file_get.add_argument("src", help="Glasses file to copy")
    parser_file_get.add_argument("dest", help="Local destination directory/filename")

    parser_file_put = subparsers.add_parser("put", help="Copy a file to the glasses")
    parser_file_put.add_argument("file_type", choices=["EPUB", "JSON"], help="Type of file to put")
    parser_file_put.add_argument("src", help="Local file to copy")

    parser_file_put = subparsers.add_parser("transfer", help="Transfer a book to the glasses")
    parser_file_put.add_argument("uuid", help="UUID of the book to transfer")
    parser_file_put.add_argument("json_src", help="json with readable.json data of the book to transfer")
    parser_file_put.add_argument("epub_src", help="EPUB file of the book to transfer")

    parser_screenshot = subparsers.add_parser("screenshot", help="Grab a screenshot from the glasses")
    parser_screenshot.add_argument("dest", help="Local destination directory/filename")

    subparsers = subparsers.add_parser("restart", help="Restart the glasses")

    args = parser.parse_args()

    # Configure logging
    logging.basicConfig(
        level=getattr(logging, args.log_level), format="%(asctime)s - %(levelname)s - %(message)s"
    )

    c = Client()
    c.start()
    if c.state != ClientState.State.CONNECTED:
        logger.error("Client is not connected.")
        return

    if args.action == "ls":
        file_list_future = c.file_list(args.directory)
        file_list = file_list_future.result()
        logger.debug(f"Files in {args.directory}: {file_list}")
        if not file_list:
            logger.warning(f"No files in {args.directory}")
        else:
            print(" ".join(file_list))

    elif args.action == "get":
        file_get_future = c.file_get(args.src)
        file_data = file_get_future.result()
        if file_data is None:
            logger.error(f"Failed to get {args.src}")
            return

        # If args.dest is a directory then append the filename from args.src
        if pathlib.Path(args.dest).is_dir():
            args.dest = pathlib.Path(args.dest) / pathlib.Path(args.src).name

        with open(args.dest, "wb") as f:
            f.write(file_data)
        logger.info(f"Saved {args.src} to {args.dest}")

    elif args.action == "put":
        with open(args.src, "rb") as f:
            success = c._file_put(args.file_type, f)
            if not success:
                logger.error(f"Failed to put {args.src}")
                return

    elif args.action == "transfer":
        with open(args.json_src, "rb") as json_file:
            with open(args.epub_src, "rb") as epub_file:
                transfer_book_future = c.transfer_book(args.uuid, json_file, epub_file)
                success = transfer_book_future.result(200)
                if not success:
                    logger.error(
                        f"Failed to transfer book with UUID {args.uuid}, json {args.json_src} and epub {args.epub_src}"
                    )
                    return

    elif args.action == "restart":
        c.restart()

    elif args.action == "screenshot":
        screenshot_future = c.get_screenshot()
        screenshot = screenshot_future.result()
        if screenshot is None:
            logger.error("Failed to get screenshot")
            return

        from PIL import Image

        img = Image.frombytes("1", (256, 256), screenshot, "raw")
        img = img.convert("RGB")
        img.save(args.dest)

        logger.info(f"Saved screenshot to {args.dest}")


if __name__ == "__main__":
    main()
