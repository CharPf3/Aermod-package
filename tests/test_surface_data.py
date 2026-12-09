"""Tests for locating and checking GHCNh surface files."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from autoaermod.surface_data import (
    build_ghcnh_file,
    validate_ghcnh_contents,
)


GHCNH_HEADER = "STATION|Station_name|DATE|Year|Month|Day|Hour|Minute"


def build_ghcnh_text(months, station="USW00012924", year=2024):
    """Return a minimal GHCNh file with one row for each month given."""
    rows = [GHCNH_HEADER]

    for month in months:
        rows.append(
            f"{station}|CORPUS CHRISTI|"
            f"{year}-{month:02d}-01T00:00:00|"
            f"{year}|{month:02d}|01|00|00"
        )

    return "\n".join(rows) + "\n"


class GhcnhFileTests(unittest.TestCase):
    def test_builds_by_year_url(self):
        filename, file_url = build_ghcnh_file(
            "usw00012924",
            2025,
        )

        self.assertEqual(
            filename,
            "GHCNh_USW00012924_2025.psv",
        )
        self.assertEqual(
            file_url,
            "https://www.ncei.noaa.gov/oa/"
            "global-historical-climatology-network/"
            "hourly/access/by-year/2025/psv/"
            "GHCNh_USW00012924_2025.psv",
        )


class GhcnhValidationTests(unittest.TestCase):
    def write_file(self, directory, text):
        file_path = Path(directory) / "surface.psv"
        file_path.write_text(text, encoding="utf-8")
        return file_path

    def test_accepts_full_year(self):
        with TemporaryDirectory() as temporary_directory:
            file_path = self.write_file(
                temporary_directory,
                build_ghcnh_text(range(1, 13)),
            )

            self.assertEqual(
                validate_ghcnh_contents(
                    file_path,
                    "USW00012924",
                    2024,
                ),
                file_path,
            )

    def test_rejects_missing_months(self):
        with TemporaryDirectory() as temporary_directory:
            file_path = self.write_file(
                temporary_directory,
                build_ghcnh_text([1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12]),
            )

            with self.assertRaisesRegex(ValueError, "April"):
                validate_ghcnh_contents(
                    file_path,
                    "USW00012924",
                    2024,
                )

    def test_rejects_other_station(self):
        with TemporaryDirectory() as temporary_directory:
            file_path = self.write_file(
                temporary_directory,
                build_ghcnh_text(
                    range(1, 13),
                    station="USW00012912",
                ),
            )

            with self.assertRaisesRegex(ValueError, "does not match"):
                validate_ghcnh_contents(
                    file_path,
                    "USW00012924",
                    2024,
                )

    def test_rejects_other_year(self):
        with TemporaryDirectory() as temporary_directory:
            file_path = self.write_file(
                temporary_directory,
                build_ghcnh_text(range(1, 13), year=2023),
            )

            with self.assertRaisesRegex(ValueError, "does not match"):
                validate_ghcnh_contents(
                    file_path,
                    "USW00012924",
                    2024,
                )

    def test_rejects_isd_data(self):
        with TemporaryDirectory() as temporary_directory:
            file_path = self.write_file(
                temporary_directory,
                "0000722510129242024010100000\n",
            )

            with self.assertRaisesRegex(ValueError, "not in GHCNh format"):
                validate_ghcnh_contents(
                    file_path,
                    "USW00012924",
                    2024,
                )


if __name__ == "__main__":
    unittest.main()
