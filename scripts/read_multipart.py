import argparse
import base64
import os


def parse_multipart(data, boundary, output_filename):
    parts = data.split(boundary)

    for part in parts:
        part = part.strip()
        if not part or part == b"--":
            continue

        # Only replace newlines in the headers section, not the content
        if b"\r\n\r\n" in part:
            header_content_split = part.split(b"\r\n\r\n", 1)
            headers = header_content_split[0].replace(b"\r\n", b"\n").replace(b"\r", b"\n")
            content = header_content_split[1]
            headers = headers.strip().split(b"\n")

            disposition = None
            encoding = None
            for header in headers:
                if header.startswith(b"Content-Disposition"):
                    disposition = header
                elif header.startswith(b"Content-Transfer-Encoding"):
                    encoding = header.split(b":")[1].strip().lower()

            if not disposition:
                continue

            if b"filename" in disposition:
                # Decode content if encoding is specified
                if encoding == b"base64":
                    content = base64.b64decode(content)
                elif encoding == b"quoted-printable":
                    content = content.decode("quoted-printable").encode("latin1")
                # You can add more encodings if needed

                # Save binary data
                filename = disposition.split(b'filename="')[1].split(b'"')[0].decode("utf-8")
                with open(output_filename, "wb") as f:
                    f.write(content)  # Write binary data directly
                print(f"Binary data extracted to {output_filename}")
            else:
                # Print the other parts
                name = disposition.split(b'name="')[1].split(b'"')[0].decode("utf-8")
                print(f"{name}: {content.decode('utf-8').strip()}")
        else:
            print(
                f"Warning: Part does not have expected headers and content. Skipping this part.\nContent: {part[:100]}..."
            )


def main():
    parser = argparse.ArgumentParser(description="Parse a multipart file and extract binary data.")
    parser.add_argument("multipart_file", type=str, help="The path to the multipart file.")
    parser.add_argument("output_file", type=str, help="The path to save the extracted binary data.")

    args = parser.parse_args()

    with open(args.multipart_file, "rb") as f:  # Open file in binary mode
        data = f.read()

    boundary = b"--SIND12345"  # Boundary as bytes
    parse_multipart(data, boundary, args.output_file)


if __name__ == "__main__":
    main()
