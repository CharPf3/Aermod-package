"""Tests for planning decisions, without touching the network."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from autoaermod.upper_air_data import load_upper_air_stations
from autoaermod.workflow import (
    check_requested_years,
    choose_surface_format,
    download_site_inputs,
    format_station_name,
    iter_available_surface_stations,
    name_terrain_files,
    prepare_surface_stations,
    site_summary_lines,
)


LAST_COMPLETE_YEAR = date.today().year - 1

STATIONS = [
    {
        "wban": "12924",
        "ghcnh_id": "USW00012924",
        "station_name": "Corpus Christi",
        "state": "TX",
        "latitude": "27.77",
        "longitude": "-97.51",
    },
    {
        "wban": "94018",
        "ghcnh_id": "USW00094018",
        "station_name": "Kingsville",
        "state": "TX",
        "latitude": "27.50",
        "longitude": "-97.80",
    },
    {
        "wban": "12912",
        "ghcnh_id": "USW00012912",
        "station_name": "Victoria",
        "state": "TX",
        "latitude": "28.86",
        "longitude": "-96.93",
    },
]


class StationNameTests(unittest.TestCase):
    def test_file_names_from_real_station_names(self):
        cases = {
            "Corpus Christi": "CorpusChristi",
            "Denver (Stapleton Int'l Airp)": "DenverStapletonIntlAirp",
            "Chicago O'Hare AP": "ChicagoOhareAp",
            "Wilkes-Barre/Scranton/Avoca": "WilkesBarre",
            "CORPUS CHRISTI/INT.; TX.": "CorpusChristi",
            "GRAND JUNCTION/WALKER FIELD; C": "GrandJunction",
        }

        for station_name, expected in cases.items():
            with self.subTest(station_name=station_name):
                self.assertEqual(
                    format_station_name(station_name),
                    expected,
                )


class RequestedYearTests(unittest.TestCase):
    def test_returns_every_year_in_range(self):
        self.assertEqual(
            check_requested_years(2020, 2024, "ghcnh"),
            [2020, 2021, 2022, 2023, 2024],
        )

    def test_rejects_year_that_is_not_over(self):
        with self.assertRaisesRegex(ValueError, "not over yet"):
            check_requested_years(
                LAST_COMPLETE_YEAR,
                LAST_COMPLETE_YEAR + 1,
                "ghcnh",
            )

    def test_rejects_isd_after_it_stopped(self):
        with self.assertRaisesRegex(ValueError, "use GHCNh"):
            check_requested_years(2024, 2025, "isd")

    def test_uses_older_format_unless_years_need_newer(self):
        # ISD works with every AERMET version but ends with 2024.
        self.assertEqual(choose_surface_format(2024), "isd")
        self.assertEqual(choose_surface_format(2025), "ghcnh")

    def test_rejects_reversed_range(self):
        with self.assertRaises(ValueError):
            check_requested_years(2024, 2020, "ghcnh")


class SurfaceSelectionTests(unittest.TestCase):
    @patch("autoaermod.workflow.remote_file_exists")
    def test_skips_stations_missing_a_year(self, mock_exists):
        # Kingsville has no 2024 file.
        mock_exists.side_effect = (
            lambda url: "USW00094018_2024" not in url
        )
        skipped_stations = []

        available_stations = list(
            iter_available_surface_stations(
                (27.77, -97.50),
                STATIONS,
                [2023, 2024],
                "ghcnh",
                skipped_stations,
            )
        )

        self.assertEqual(
            [station["wban"] for station in available_stations],
            ["12924", "12912"],
        )
        self.assertEqual(
            [station["wban"] for station in skipped_stations],
            ["94018"],
        )
        self.assertEqual(
            sorted(available_stations[0]["surface_files"]),
            [2023, 2024],
        )

    @patch("autoaermod.workflow.prepare_surface_station")
    def test_replaces_station_with_incomplete_data(self, mock_prepare):
        def prepare(station, rank, *args, **kwargs):
            if station["wban"] == "12924":
                raise ValueError("no observations for December")
            return {**station, "rank": rank}

        mock_prepare.side_effect = prepare
        plan = {
            "surface_station_count": 1,
            "surface_stations": [STATIONS[0]],
            "surface_candidates": iter([STATIONS[2]]),
            "skipped_surface_stations": [],
            "years": [2024],
            "surface_format": "ghcnh",
        }

        prepared_stations = prepare_surface_stations(
            plan,
            "downloads",
            "AERMET",
        )

        self.assertEqual(
            [
                (station["wban"], station["rank"])
                for station in prepared_stations
            ],
            [("12912", 1)],
        )
        self.assertEqual(
            plan["skipped_surface_stations"][0]["reason"],
            "no observations for December",
        )

    @patch("autoaermod.workflow.prepare_surface_station")
    def test_fails_when_replacements_run_out(self, mock_prepare):
        mock_prepare.side_effect = ValueError("incomplete")
        plan = {
            "surface_station_count": 1,
            "surface_stations": [STATIONS[0]],
            "surface_candidates": iter([]),
            "skipped_surface_stations": [],
            "years": [2024],
            "surface_format": "ghcnh",
        }

        with self.assertRaisesRegex(ValueError, "Only 0 surface"):
            prepare_surface_stations(
                plan,
                "downloads",
                "AERMET",
            )


class TerrainOutputTests(unittest.TestCase):
    def test_gives_terrain_files_readable_names(self):
        for file_count, expected_names in (
            (1, ["terrain_10m.tif"]),
            (2, ["terrain_10m_1.tif", "terrain_10m_2.tif"]),
        ):
            with (
                self.subTest(file_count=file_count),
                TemporaryDirectory() as temporary_directory,
            ):
                downloaded_files = []

                for number in range(file_count):
                    downloaded_file = (
                        Path(temporary_directory)
                        / f"dem_9daaf81dc24a{number}.tiff"
                    )
                    downloaded_file.write_bytes(b"terrain")
                    downloaded_files.append(downloaded_file)

                named_files = name_terrain_files(downloaded_files)

                self.assertEqual(
                    [named_file.name for named_file in named_files],
                    expected_names,
                )
                self.assertEqual(
                    sorted(
                        path.name
                        for path in Path(temporary_directory).iterdir()
                    ),
                    expected_names,
                )


class SummaryTests(unittest.TestCase):
    def test_lists_stations_with_distance_and_id(self):
        lines = site_summary_lines({
            "surface_stations": [
                {**STATIONS[0], "distance_miles": 0.3},
            ],
            "skipped_surface_stations": [
                {**STATIONS[1], "reason": "no data for 2024"},
            ],
            "upper_air_stations": [
                {
                    "igra_id": "USM00072251",
                    "station_name": "Corpus Christi",
                    "state": "TX",
                    "distance_miles": 0.9,
                },
            ],
            "skipped_upper_air_stations": [],
        })

        self.assertEqual(
            lines,
            [
                "Surface stations:",
                "  1. Corpus Christi, TX: 0.3 miles (WBAN 12924)",
                "     Skipped Kingsville, TX: no data for 2024",
                "Upper-air stations:",
                "  1. Corpus Christi, TX: 0.9 miles (USM00072251)",
            ],
        )

    def test_tidies_upper_air_station_names(self):
        with TemporaryDirectory() as temporary_directory:
            station_list = Path(temporary_directory) / "stations.txt"
            station_list.write_text(
                "USM00072520  40.5167  -80.2167  361.0 PA "
                "PITTSBURGH/GREATER PITTSBURGH  1948 2026  60751\n",
                encoding="utf-8",
            )

            stations = load_upper_air_stations(station_list, 2022, 2024)

        self.assertEqual(
            (stations[0]["station_name"], stations[0]["state"]),
            ("Pittsburgh", "PA"),
        )


class DownloadCleanupTests(unittest.TestCase):
    @patch(
        "autoaermod.workflow.download_site_terrain",
        return_value=((-97.6, 27.7, -97.4, 27.8), []),
    )
    @patch("autoaermod.workflow.prepare_upper_air_stations")
    @patch("autoaermod.workflow.prepare_surface_stations")
    def test_removes_raw_downloads_after_success(
        self,
        mock_surface,
        mock_upper_air,
        mock_terrain,
    ):
        with TemporaryDirectory() as temporary_directory:
            download_directory = Path(temporary_directory) / "downloads"

            def save_raw_file(plan, directory, *args, **kwargs):
                Path(directory).mkdir()
                (Path(directory) / "GHCNh_2024.psv").write_text("raw")
                return []

            mock_surface.side_effect = save_raw_file
            mock_upper_air.return_value = []

            download_site_inputs(
                {
                    "years": [2024],
                    "surface_format": "ghcnh",
                    "skipped_surface_stations": [],
                    "skipped_upper_air_stations": [],
                    "facility_coordinates": (27.77, -97.50),
                },
                temporary_directory,
                terrain_radius_km=5,
            )

            self.assertFalse(download_directory.exists())


if __name__ == "__main__":
    unittest.main()
