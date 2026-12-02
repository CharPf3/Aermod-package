"""Tests for the autoaermod command's input checks and run summary."""

import contextlib
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from autoaermod import cli
from autoaermod.station_search import (
    SURFACE_DATA_FILE,
    load_surface_stations,
)


SURFACE_STATIONS = load_surface_stations(SURFACE_DATA_FILE)


class YearParsingTests(unittest.TestCase):
    def test_accepts_single_year_and_ranges(self):
        cases = {
            "2024": (2024, 2024),
            "2020-2024": (2020, 2024),
            " 2020 - 2024 ": (2020, 2024),
            "2020–2024": (2020, 2024),
        }

        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(cli.parse_years(text), expected)

    def test_rejects_other_text(self):
        for text in ("24", "2020-24", "2024-2020", "last year"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    cli.parse_years(text)


class CoverageTests(unittest.TestCase):
    def test_accepts_us_sites_and_territories(self):
        for coordinates in (
            (27.77, -97.50),
            (61.17, -150.02),
            (13.48, 144.80),
        ):
            with self.subTest(coordinates=coordinates):
                cli.check_coverage(*coordinates, SURFACE_STATIONS)

    def test_suggests_missing_minus_sign(self):
        with self.assertRaisesRegex(ValueError, "did you mean -97.5"):
            cli.check_coverage(27.77, 97.50, SURFACE_STATIONS)

    def test_rejects_site_outside_us(self):
        with self.assertRaisesRegex(ValueError, "U.S. sites only"):
            cli.check_coverage(51.5, -0.12, SURFACE_STATIONS)


class TerrainEstimateTests(unittest.TestCase):
    def test_matches_downloaded_corpus_christi_file(self):
        # A 5 km test download there was 1096 x 974 pixels, 4.28 MB.
        self.assertAlmostEqual(
            cli.estimate_terrain_megabytes(27.77, 5),
            4.28,
            delta=0.05,
        )


FAKE_PLAN = {
    "surface_stations": [],
    "skipped_surface_stations": [],
    "upper_air_stations": [],
    "skipped_upper_air_stations": [],
}

FAKE_SITE_INPUTS = {
    "skipped_surface_stations": [],
    "skipped_upper_air_stations": [],
    "surface_stations": [],
    "upper_air_stations": [],
    "terrain_bounding_box": (-97.6, 27.7, -97.4, 27.8),
    "terrain_files": [],
}


@patch("autoaermod.cli.sys.stdin.isatty", return_value=False)
class MainTests(unittest.TestCase):
    def run_main(self, argv):
        output = io.StringIO()
        errors = io.StringIO()

        with (
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(errors),
        ):
            exit_code = cli.main(argv)

        return exit_code, output.getvalue(), errors.getvalue()

    @patch("autoaermod.cli.download_site_inputs", return_value=FAKE_SITE_INPUTS)
    @patch("autoaermod.cli.plan_site_inputs", return_value=FAKE_PLAN)
    def test_full_options_run_without_prompts(
        self,
        mock_plan,
        mock_download,
        mock_isatty,
    ):
        with TemporaryDirectory() as temporary_directory:
            output_directory = Path(temporary_directory)

            exit_code, output, errors = self.run_main([
                "--site", "Corpus Christi Plant",
                "--lat", "27.77",
                "--lon", "-97.50",
                "--years", "2020-2024",
                "--terrain-radius-km", "75",
                "--surface-stations", "2",
                "--upper-air-stations", "1",
                "--output", str(output_directory),
            ])

            self.assertEqual(exit_code, 0, errors)
            mock_plan.assert_called_once_with(
                (27.77, -97.50),
                2020,
                2024,
                2,
                1,
                surface_format="isd",
            )
            self.assertIn("150 x 150 km square", output)

            summary = (
                output_directory
                / cli.SUMMARY_FILENAME
            ).read_text(encoding="utf-8")

            self.assertIn("Site: Corpus Christi Plant", summary)
            # The years chose the format, so the repeat command leaves
            # it out.
            self.assertIn(
                "Surface data format: ISD (.txt files), readable by "
                "every AERMET version",
                summary,
            )
            self.assertNotIn("--surface-format", summary)
            self.assertIn("--years 2020-2024", summary)
            self.assertIn("--terrain-radius-km 75", summary)

    def test_missing_options_fail_without_a_terminal(self, mock_isatty):
        exit_code, output, errors = self.run_main([
            "--lat", "27.77",
            "--lon", "-97.50",
        ])

        self.assertEqual(exit_code, 1)
        self.assertIn("--years", errors)
        self.assertIn("--terrain-radius-km", errors)

    def test_wrong_longitude_sign_is_reported(self, mock_isatty):
        exit_code, output, errors = self.run_main([
            "--lat", "27.77",
            "--lon", "97.50",
            "--years", "2024",
            "--terrain-radius-km", "75",
            "--surface-stations", "1",
            "--upper-air-stations", "1",
        ])

        self.assertEqual(exit_code, 1)
        self.assertIn("did you mean -97.5", errors)


class PromptTests(unittest.TestCase):
    def collect(self, answers):
        """Run the prompts with typed answers; return settings and prompts."""
        arguments = cli.build_parser().parse_args([
            "--years", "2024",
            "--terrain-radius-km", "10",
            "--surface-stations", "1",
            "--upper-air-stations", "1",
        ])
        prompts = []

        def fake_input(prompt):
            prompts.append(prompt)
            return answers.pop(0)

        with (
            patch("builtins.input", side_effect=fake_input),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            settings = cli.collect_settings(
                arguments,
                SURFACE_STATIONS,
                interactive=True,
            )

        return settings, prompts

    def test_sign_slip_reasks_only_longitude(self):
        settings, prompts = self.collect(
            ["", "40.02", "105.20", ""]
        )

        self.assertEqual(
            (settings["latitude"], settings["longitude"]),
            (40.02, -105.20),
        )
        self.assertEqual(
            sum("latitude" in prompt for prompt in prompts),
            1,
        )
        self.assertIn("Enter for -105.2", prompts[-1])

    def test_site_outside_us_reasks_both(self):
        settings, prompts = self.collect(
            ["", "51.5", "-0.12", "40.02", "-105.20"]
        )

        self.assertEqual(
            (settings["latitude"], settings["longitude"]),
            (40.02, -105.20),
        )
        self.assertEqual(
            sum("latitude" in prompt for prompt in prompts),
            2,
        )


@patch("autoaermod.cli.sys.stdin.isatty", return_value=True)
class ChangeAnswersTests(unittest.TestCase):
    @patch("autoaermod.cli.download_site_inputs", return_value=FAKE_SITE_INPUTS)
    @patch("autoaermod.cli.plan_site_inputs", return_value=FAKE_PLAN)
    def test_fixes_one_answer_and_keeps_the_rest(
        self,
        mock_plan,
        mock_download,
        mock_isatty,
    ):
        # Typed 1 surface station by mistake, then changed it to 2.
        answers = [
            "Plant", "27.77", "-97.50", "2024", "10", "1", "1",
            "c",
            "", "", "", "", "", "2", "",
            "y",
        ]
        prompts = []

        def fake_input(prompt):
            prompts.append(prompt)
            return answers.pop(0)

        with (
            TemporaryDirectory() as temporary_directory,
            patch("builtins.input", side_effect=fake_input),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            exit_code = cli.main(["--output", temporary_directory])

        self.assertEqual(exit_code, 0)
        self.assertEqual(answers, [])
        self.assertEqual(
            [call.args for call in mock_plan.call_args_list],
            [
                ((27.77, -97.50), 2024, 2024, 1, 1),
                ((27.77, -97.50), 2024, 2024, 2, 1),
            ],
        )
        self.assertIn("Number of surface stations (Enter for 1): ", prompts)
        mock_download.assert_called_once()


class OutputFolderTests(unittest.TestCase):
    def test_names_folder_after_site_or_coordinates(self):
        settings = {
            "site": "Corpus Christi Plant",
            "latitude": 27.77,
            "longitude": -97.5,
            "first_year": 2020,
            "last_year": 2024,
        }

        self.assertEqual(
            cli.default_output_directory(settings).name,
            "CorpusChristiPlant_2020-2024",
        )

        settings["site"] = None
        settings["first_year"] = 2024

        self.assertEqual(
            cli.default_output_directory(settings).name,
            "27.77_-97.50_2024",
        )


if __name__ == "__main__":
    unittest.main()
