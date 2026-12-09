"""Download remote files without loading them entirely into memory."""

from pathlib import Path
import shutil

import requests


def remote_file_exists(file_url):
    """Return whether a URL points to a file, without downloading it."""
    response = requests.head(
        file_url,
        allow_redirects=True,
        timeout=30,
    )

    if response.status_code == 404:
        return False

    response.raise_for_status()

    return True


def print_progress(
    filename,
    received_bytes,
    total_bytes,
    bar_width=20,
):
    """Redraw one line showing how much of a file has arrived.

    The line is kept narrower than the terminal: a line that wraps
    cannot be redrawn in place, so every update would leave a copy.
    """
    received_mb = received_bytes / 1_000_000

    if total_bytes:
        amount = (
            f"{received_mb:5.1f} of "
            f"{total_bytes / 1_000_000:.1f} MB"
        )
    else:
        amount = f"{received_mb:5.1f} MB"

    available = shutil.get_terminal_size().columns - 1

    # Shorten the name only if the amount alone would not fit.
    name_room = max(available - len(amount) - 6, 1)
    prefix = f"    {filename[:name_room]}  "

    # The bar shrinks to fit, and is left out if too little room remains.
    bar_width = min(bar_width, available - len(prefix) - len(amount) - 3)

    if total_bytes and bar_width >= 5:
        filled = int(bar_width * received_bytes / total_bytes)
        bar = "#" * filled + "-" * (bar_width - filled)
        status = f"[{bar}] {amount}"
    else:
        status = amount

    print(
        f"\r{prefix}{status}",
        end="",
        flush=True,
    )


def download_file(
    file_url,
    destination_directory,
    chunk_size=1024 * 1024,
    show_progress=False,
):
    """Download a file in chunks and return its saved path.

    A file that already exists is reused instead of downloaded again.
    """
    destination_directory = Path(
        destination_directory
    )

    destination_directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    filename = file_url.rsplit("/", 1)[-1]

    destination_path = (
        destination_directory
        / filename
    )

    # Only finished downloads get the final name, so an existing file
    # is complete and safe to reuse.
    if destination_path.is_file():
        if show_progress:
            print(f"    {filename}  already downloaded")

        return destination_path

    partial_path = destination_path.with_name(
        f"{filename}.part"
    )

    with requests.get(
        file_url,
        stream=True,
        timeout=60,
    ) as response:
        response.raise_for_status()

        total_bytes = int(
            response.headers.get("Content-Length", 0)
        )
        received_bytes = 0

        with partial_path.open(
            mode="wb"
        ) as downloaded_file:

            for chunk in response.iter_content(
                chunk_size=chunk_size
            ):
                if chunk:
                    downloaded_file.write(chunk)
                    received_bytes += len(chunk)

                    if show_progress:
                        print_progress(
                            filename,
                            received_bytes,
                            total_bytes,
                        )

    if show_progress:
        print()

    partial_path.replace(destination_path)

    return destination_path
