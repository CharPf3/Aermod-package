"""Tests for streaming downloads without touching the network."""

import contextlib
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import requests

from autoaermod.file_download import (
    download_file,
    print_progress,
    remote_file_exists,
)


FILE_URL = "https://example.com/data/station.gz"


def fake_response(chunks, error=None):
    """Return a stand-in for a streamed requests response."""
    response = MagicMock()
    response.iter_content.return_value = chunks
    response.headers = {
        "Content-Length": str(sum(len(chunk) for chunk in chunks))
    }

    if error is not None:
        response.raise_for_status.side_effect = error

    response.__enter__.return_value = response
    return response


class DownloadFileTests(unittest.TestCase):
    @patch("autoaermod.file_download.requests.get")
    def test_saves_file_under_url_name(self, mock_get):
        mock_get.return_value = fake_response(
            [b"first ", b"second"]
        )

        with TemporaryDirectory() as temporary_directory:
            saved_path = download_file(
                FILE_URL,
                temporary_directory,
            )

            self.assertEqual(saved_path.name, "station.gz")
            self.assertEqual(
                saved_path.read_bytes(),
                b"first second",
            )
            self.assertEqual(
                list(Path(temporary_directory).iterdir()),
                [saved_path],
            )

    @patch("autoaermod.file_download.requests.get")
    def test_reuses_existing_file(self, mock_get):
        with TemporaryDirectory() as temporary_directory:
            existing_path = (
                Path(temporary_directory)
                / "station.gz"
            )
            existing_path.write_bytes(b"already here")

            saved_path = download_file(
                FILE_URL,
                temporary_directory,
            )

            self.assertEqual(saved_path, existing_path)
            mock_get.assert_not_called()

    @patch("autoaermod.file_download.requests.get")
    def test_failed_download_leaves_no_finished_file(self, mock_get):
        mock_get.return_value = fake_response(
            [],
            error=requests.HTTPError("404 Client Error"),
        )

        with TemporaryDirectory() as temporary_directory:
            with self.assertRaises(requests.HTTPError):
                download_file(
                    FILE_URL,
                    temporary_directory,
                )

            self.assertFalse(
                (
                    Path(temporary_directory)
                    / "station.gz"
                ).exists()
            )


@patch(
    "autoaermod.file_download.shutil.get_terminal_size",
    return_value=os.terminal_size((80, 24)),
)
class DownloadProgressTests(unittest.TestCase):
    @patch("autoaermod.file_download.requests.get")
    def test_shows_progress_then_reuse(self, mock_get, mock_size):
        mock_get.return_value = fake_response(
            [b"x" * 600_000, b"x" * 600_000]
        )

        with TemporaryDirectory() as temporary_directory:
            first_run = io.StringIO()

            with contextlib.redirect_stdout(first_run):
                download_file(
                    FILE_URL,
                    temporary_directory,
                    show_progress=True,
                )

            second_run = io.StringIO()

            with contextlib.redirect_stdout(second_run):
                download_file(
                    FILE_URL,
                    temporary_directory,
                    show_progress=True,
                )

        self.assertIn(
            "[####################]   1.2 of 1.2 MB",
            first_run.getvalue(),
        )
        self.assertTrue(first_run.getvalue().endswith("\n"))
        self.assertIn(
            "station.gz  already downloaded",
            second_run.getvalue(),
        )

    def test_progress_fits_narrow_terminals(self, mock_size):
        # A line wider than the terminal wraps, and then every redraw
        # leaves a broken copy on screen.
        filename = "USM00072520-data.txt.zip"

        for columns in (75, 50, 30):
            with self.subTest(columns=columns):
                mock_size.return_value = os.terminal_size((columns, 24))
                output = io.StringIO()

                with contextlib.redirect_stdout(output):
                    print_progress(filename, 33_600_000, 94_500_000)

                line = output.getvalue().lstrip("\r")

                self.assertLess(len(line), columns)
                self.assertTrue(line.endswith("33.6 of 94.5 MB"))


class RemoteFileExistsTests(unittest.TestCase):
    @patch("autoaermod.file_download.requests.head")
    def test_found_and_missing_files(self, mock_head):
        for status_code, expected in ((200, True), (404, False)):
            with self.subTest(status_code=status_code):
                mock_head.return_value = MagicMock(
                    status_code=status_code
                )

                self.assertIs(
                    remote_file_exists(FILE_URL),
                    expected,
                )

    @patch("autoaermod.file_download.requests.head")
    def test_server_error_is_not_treated_as_missing(self, mock_head):
        # An outage must not look like "this station has no data".
        response = MagicMock(status_code=503)
        response.raise_for_status.side_effect = requests.HTTPError(
            "503 Server Error"
        )
        mock_head.return_value = response

        with self.assertRaises(requests.HTTPError):
            remote_file_exists(FILE_URL)


if __name__ == "__main__":
    unittest.main()
