"""Tests for loading upper-air stations and splitting archives by year."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from autoaermod.upper_air_data import (
    UPPER_AIR_STATION_FILE,
    extract_upper_air_years,
    load_upper_air_stations,
)


def build_igra_text(years, station="USM00072251"):
    """Return two soundings per year, each with one data level."""
    lines = []

    for year in years:
        for hour in ("00", "12"):
            lines.append(
                f"#{station} {year} 01 01 {hour} 2300    1 ncdc-gts ncdc-gts\n"
            )
            lines.append(
                "21 -9999 101300   14B  248B -9999   -9999   180    51\n"
            )

    return "".join(lines)


class UpperAirSplitTests(unittest.TestCase):
    def write_archive(self, directory, text):
        archive_path = Path(directory) / "USM00072251-data.txt.zip"

        with ZipFile(archive_path, "w") as archive:
            archive.writestr("USM00072251-data.txt", text)

        return archive_path

    def test_writes_only_requested_years(self):
        with TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            archive_path = self.write_archive(
                directory,
                build_igra_text([2022, 2023, 2024, 2025]),
            )
            year_paths = {
                2023: directory / "2023.txt",
                2024: directory / "2024.txt",
            }

            sounding_counts = extract_upper_air_years(
                archive_path,
                "USM00072251",
                year_paths,
            )

            self.assertEqual(
                sounding_counts,
                {2023: 2, 2024: 2},
            )

            for year, path in year_paths.items():
                with self.subTest(year=year):
                    headers = [
                        line
                        for line in path.read_text(
                            encoding="ascii"
                        ).splitlines()
                        if line.startswith("#")
                    ]

                    self.assertEqual(len(headers), 2)
                    self.assertTrue(
                        all(
                            line[13:17] == str(year)
                            for line in headers
                        )
                    )

    def test_rejects_year_without_soundings(self):
        with TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            archive_path = self.write_archive(
                directory,
                build_igra_text([2022, 2024]),
            )

            with self.assertRaisesRegex(
                ValueError,
                "no soundings for 2023",
            ):
                extract_upper_air_years(
                    archive_path,
                    "USM00072251",
                    {
                        2023: directory / "2023.txt",
                        2024: directory / "2024.txt",
                    },
                )

    def test_rejects_other_station(self):
        with TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            archive_path = self.write_archive(
                directory,
                build_igra_text([2024], station="USM00072250"),
            )

            with self.assertRaisesRegex(ValueError, "does not match"):
                extract_upper_air_years(
                    archive_path,
                    "USM00072251",
                    {2024: directory / "2024.txt"},
                )


class UpperAirStationListTests(unittest.TestCase):
    def test_range_needs_stations_covering_every_year(self):
        single_year = load_upper_air_stations(
            UPPER_AIR_STATION_FILE,
            2024,
            2024,
        )
        year_range = load_upper_air_stations(
            UPPER_AIR_STATION_FILE,
            2000,
            2024,
        )

        self.assertTrue(year_range)
        self.assertLessEqual(
            len(year_range),
            len(single_year),
        )
        self.assertTrue(
            all(
                station["start_year"] <= 2000
                and station["end_year"] >= 2024
                for station in year_range
            )
        )


if __name__ == "__main__":
    unittest.main()
