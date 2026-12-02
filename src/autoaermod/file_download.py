"""Download remote files without loading them entirely into memory."""

from pathlib import Path

import requests


def download_file(
    file_url,
    destination_directory,
    chunk_size=1024 * 1024,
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

        with partial_path.open(
            mode="wb"
        ) as downloaded_file:

            for chunk in response.iter_content(
                chunk_size=chunk_size
            ):
                if chunk:
                    downloaded_file.write(chunk)

    partial_path.replace(destination_path)

    return destination_path
