"""The autoaermod command: gather AERMOD inputs for one U.S. facility."""

import argparse
from datetime import date
from importlib.metadata import version
import math
from pathlib import Path
import re
import shlex
import sys

import requests

from .station_search import (
    SURFACE_DATA_FILE,
    find_nearest_station,
    load_surface_stations,
)
from .workflow import (
    SURFACE_FORMATS,
    choose_surface_format,
    download_site_inputs,
    format_station_name,
    plan_site_inputs,
    site_summary_lines,
    station_lines,
)


# Every U.S. site is well within this distance of a listed station, so
# anything farther is outside the area the station lists cover.
MAX_NEAREST_STATION_MILES = 250

SUMMARY_FILENAME = "run_summary.txt"

# Say which AERMET versions can read the files, so someone on an older
# version notices before anything downloads.
SURFACE_FORMAT_LINES = {
    "ghcnh": (
        "Surface data format: GHCNh (.psv files), needed for 2025 and "
        "later; requires AERMET 26135 (May 2026) or newer"
    ),
    "isd": (
        "Surface data format: ISD (.txt files), readable by every "
        "AERMET version"
    ),
}


# Input checks shared by command-line options and prompts
def parse_latitude(text):
    latitude = float(text)

    if not -90 <= latitude <= 90:
        raise ValueError("latitude must be between -90 and 90")

    return latitude


def parse_longitude(text):
    longitude = float(text)

    if not -180 <= longitude <= 180:
        raise ValueError("longitude must be between -180 and 180")

    return longitude


def parse_years(text):
    """Return (first, last) from text such as "2024" or "2020-2024"."""
    match = re.fullmatch(
        r"\s*(\d{4})\s*(?:[-–]\s*(\d{4})\s*)?",
        text,
    )

    if match is None:
        raise ValueError(
            "enter one year (2024) or a range (2020-2024)"
        )

    first_year = int(match.group(1))
    last_year = int(match.group(2) or first_year)

    if first_year > last_year:
        raise ValueError(
            "the first year must not be after the last year"
        )

    return first_year, last_year


def parse_radius_km(text):
    radius_km = float(text)

    if radius_km <= 0:
        raise ValueError("the radius must be greater than 0 km")

    return radius_km


def parse_station_count(text):
    station_count = int(text)

    if station_count < 1:
        raise ValueError("the number of stations must be at least 1")

    return station_count


def as_argument_type(parse):
    """Let argparse show a parser's own error message."""
    def argument_type(text):
        try:
            return parse(text)
        except ValueError as error:
            raise argparse.ArgumentTypeError(str(error)) from error

    argument_type.__name__ = parse.__name__
    return argument_type


class OutsideCoverageError(ValueError):
    """A site too far from every station, with a fix when one is likely."""

    def __init__(self, message, suggested_longitude=None):
        super().__init__(message)
        self.suggested_longitude = suggested_longitude


def check_coverage(latitude, longitude, surface_stations):
    """Raise if the site is too far from every station to be in the U.S."""
    def nearest_miles(coordinates):
        return find_nearest_station(
            coordinates,
            surface_stations,
            station_count=1,
        )[0]["distance_miles"]

    if nearest_miles((latitude, longitude)) <= MAX_NEAREST_STATION_MILES:
        return

    message = (
        f"({latitude}, {longitude}) is more than "
        f"{MAX_NEAREST_STATION_MILES} miles from every station; "
        f"autoaermod covers U.S. sites only."
    )

    # A dropped minus sign is the most common coordinate mistake.
    if (
        longitude > 0
        and nearest_miles((latitude, -longitude))
        <= MAX_NEAREST_STATION_MILES
    ):
        raise OutsideCoverageError(
            f"{message} U.S. longitudes are negative; "
            f"did you mean {-longitude}?",
            suggested_longitude=-longitude,
        )

    raise OutsideCoverageError(message)


def estimate_terrain_megabytes(latitude, radius_km):
    """Estimate the 10 m terrain download for a square around a site."""
    # 10 m terrain is stored at 1/3 arc-second, 10,800 pixels per degree,
    # with 4 bytes per pixel.
    width_km = 2 * radius_km
    rows = width_km / 110.57 * 10_800
    columns = (
        width_km
        / (111.32 * math.cos(math.radians(latitude)))
        * 10_800
    )

    return rows * columns * 4 / 1_000_000


def format_size(megabytes):
    if megabytes >= 1000:
        return f"{megabytes / 1000:.1f} GB"

    return f"{megabytes:.0f} MB"


def format_years(first_year, last_year):
    if first_year == last_year:
        return str(first_year)

    return f"{first_year}-{last_year}"


def default_output_directory(settings):
    """Name the output folder after the site, or its coordinates."""
    if settings["site"]:
        site_label = format_station_name(settings["site"])
    else:
        site_label = (
            f"{settings['latitude']:.2f}_"
            f"{settings['longitude']:.2f}"
        )

    return Path.cwd() / (
        f"{site_label}_"
        f"{format_years(settings['first_year'], settings['last_year'])}"
    )


def build_parser():
    parser = argparse.ArgumentParser(
        prog="autoaermod",
        description=(
            "Find the nearest weather stations to a U.S. facility and "
            "download checked weather and terrain files for AERMOD's "
            "preprocessors. Any required value left out is asked for."
        ),
    )
    parser.add_argument(
        "--site",
        help="optional site name, used to name the output folder",
    )
    parser.add_argument(
        "--lat",
        type=as_argument_type(parse_latitude),
        help="facility latitude in decimal degrees",
    )
    parser.add_argument(
        "--lon",
        type=as_argument_type(parse_longitude),
        help="facility longitude in decimal degrees (negative in the U.S.)",
    )
    parser.add_argument(
        "--years",
        type=as_argument_type(parse_years),
        help="one year (2024) or a range (2020-2024)",
    )
    parser.add_argument(
        "--terrain-radius-km",
        type=as_argument_type(parse_radius_km),
        help=(
            "terrain radius around the facility, in km; covers a square "
            "twice this wide so everything within the radius is included"
        ),
    )
    parser.add_argument(
        "--surface-stations",
        type=as_argument_type(parse_station_count),
        help="number of nearest surface stations to download",
    )
    parser.add_argument(
        "--upper-air-stations",
        type=as_argument_type(parse_station_count),
        help="number of nearest upper-air stations to download",
    )
    parser.add_argument(
        "--surface-format",
        choices=SURFACE_FORMATS,
        help=(
            "normally chosen from the years: ISD through 2024 (every "
            "AERMET version reads it), GHCNh when the years include "
            "2025 or later (AERMET 26135 and newer)"
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="folder to save into (default: named after the site and years)",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="download without asking for confirmation",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {version('autoaermod')}",
    )

    return parser


def ask(prompt, parse, default=None):
    """Ask until the answer passes its check; Enter accepts a default."""
    while True:
        answer = input(prompt)

        if default is not None and not answer.strip():
            return default

        try:
            return parse(answer)
        except ValueError as error:
            print(f"  {error}")


def ask_again(label, parse, previous=None, shown=None):
    """Ask a question, offering an earlier answer as the Enter default."""
    if previous is None:
        return ask(f"{label}: ", parse)

    return ask(
        f"{label} (Enter for {shown or previous}): ",
        parse,
        default=previous,
    )


def collect_settings(
    arguments,
    surface_stations,
    interactive,
    previous=None,
):
    """Combine command-line options with answers to prompts.

    With previous settings, every question is asked again with the
    earlier answer as the default, so only a mistake needs retyping.
    """
    if previous is not None:
        arguments = argparse.Namespace(**{
            **vars(arguments),
            "site": None,
            "lat": None,
            "lon": None,
            "years": None,
            "terrain_radius_km": None,
            "surface_stations": None,
            "upper_air_stations": None,
        })

    previous = previous or {}

    if not interactive:
        missing = [
            option
            for option, value in (
                ("--lat", arguments.lat),
                ("--lon", arguments.lon),
                ("--years", arguments.years),
                ("--terrain-radius-km", arguments.terrain_radius_km),
                ("--surface-stations", arguments.surface_stations),
                ("--upper-air-stations", arguments.upper_air_stations),
            )
            if value is None
        ]

        if missing:
            raise ValueError(
                f"missing {', '.join(missing)} "
                f"(needed when not running interactively)"
            )

    site = arguments.site

    if site is None and interactive:
        if previous.get("site"):
            site = input(
                f"Site name (Enter for {previous['site']}): "
            ).strip() or previous["site"]
        else:
            site = input("Site name (optional, Enter to skip): ").strip()

    latitude = arguments.lat
    longitude = arguments.lon

    while True:
        if latitude is None:
            latitude = ask_again(
                "Facility latitude",
                parse_latitude,
                previous.get("latitude"),
            )

        if longitude is None:
            longitude = ask_again(
                "Facility longitude",
                parse_longitude,
                previous.get("longitude"),
            )

        try:
            check_coverage(latitude, longitude, surface_stations)
            break
        except OutsideCoverageError as error:
            # Re-ask only values that came from prompts.
            if not interactive or (
                arguments.lat is not None
                and arguments.lon is not None
            ):
                raise

            print(f"  {error}")

            # A sign slip means the latitude was fine, so offer the
            # corrected longitude instead of starting over.
            if (
                error.suggested_longitude is not None
                and arguments.lon is None
            ):
                longitude = ask(
                    f"Facility longitude "
                    f"(Enter for {error.suggested_longitude}): ",
                    parse_longitude,
                    default=error.suggested_longitude,
                )
                continue

            latitude = arguments.lat
            longitude = arguments.lon

    if previous:
        previous_years = (previous["first_year"], previous["last_year"])
        first_year, last_year = ask_again(
            "Years",
            parse_years,
            previous_years,
            format_years(*previous_years),
        )
    else:
        first_year, last_year = arguments.years or ask(
            "Years (e.g. 2020-2024): ",
            parse_years,
        )

    terrain_radius_km = arguments.terrain_radius_km or ask_again(
        "Terrain radius around the facility, in km",
        parse_radius_km,
        previous.get("terrain_radius_km"),
        f"{previous.get('terrain_radius_km', 0):g}",
    )

    surface_station_count = arguments.surface_stations or ask_again(
        "Number of surface stations",
        parse_station_count,
        previous.get("surface_station_count"),
    )

    upper_air_station_count = arguments.upper_air_stations or ask_again(
        "Number of upper-air stations",
        parse_station_count,
        previous.get("upper_air_station_count"),
    )

    settings = {
        "site": site or None,
        "latitude": latitude,
        "longitude": longitude,
        "first_year": first_year,
        "last_year": last_year,
        "terrain_radius_km": terrain_radius_km,
        "surface_station_count": surface_station_count,
        "upper_air_station_count": upper_air_station_count,
        "surface_format": (
            arguments.surface_format
            or choose_surface_format(last_year)
        ),
    }

    settings["output_directory"] = (
        arguments.output
        or default_output_directory(settings)
    ).resolve()

    return settings


def equivalent_command(settings):
    """Return a command that repeats this run without any prompts."""
    parts = ["autoaermod"]

    if settings["site"]:
        parts += ["--site", settings["site"]]

    parts += [
        "--lat", f"{settings['latitude']}",
        "--lon", f"{settings['longitude']}",
        "--years",
        format_years(settings["first_year"], settings["last_year"]),
        "--terrain-radius-km", f"{settings['terrain_radius_km']:g}",
        "--surface-stations", str(settings["surface_station_count"]),
        "--upper-air-stations", str(settings["upper_air_station_count"]),
    ]

    # The years decide the format, so name it only if it was overridden.
    if settings["surface_format"] != choose_surface_format(
        settings["last_year"]
    ):
        parts += ["--surface-format", settings["surface_format"]]

    parts += [
        "--output", str(settings["output_directory"]),
        "--yes",
    ]

    return shlex.join(parts)


def settings_lines(settings):
    """Describe a run's settings in plain language."""
    radius_km = settings["terrain_radius_km"]
    site_label = settings["site"] or "(unnamed)"

    return [
        f"Site: {site_label} "
        f"({settings['latitude']}, {settings['longitude']})",
        f"Years: "
        f"{format_years(settings['first_year'], settings['last_year'])}",
        SURFACE_FORMAT_LINES[settings["surface_format"]],
        f"Terrain: {radius_km:g} km radius "
        f"({2 * radius_km:g} x {2 * radius_km:g} km square), "
        f"10 m detail",
        f"Output folder: {settings['output_directory']}",
    ]


def plan_lines(plan, settings):
    """Describe the planned stations and download before confirming."""
    lines = settings_lines(settings)
    lines.append("")
    lines.append("Surface stations (nearest with data for every year):")
    lines += station_lines(
        plan["surface_stations"],
        plan["skipped_surface_stations"],
    )
    lines.append("Upper-air stations:")
    lines += station_lines(
        plan["upper_air_stations"],
        plan["skipped_upper_air_stations"],
    )

    terrain_megabytes = estimate_terrain_megabytes(
        settings["latitude"],
        settings["terrain_radius_km"],
    )
    lines.append("")
    lines.append(
        f"Terrain download: about {format_size(terrain_megabytes)}"
    )
    lines.append(
        "Any station found to be missing a month is replaced by the "
        "next nearest."
    )

    return lines


def write_run_summary(settings, site_inputs):
    """Save settings, stations, and files so the run can be documented."""
    summary_path = settings["output_directory"] / SUMMARY_FILENAME
    lines = [
        f"autoaermod {version('autoaermod')} run on {date.today()}",
        "",
        *settings_lines(settings),
        "",
        "Repeat this run with:",
        equivalent_command(settings),
        "",
        *site_summary_lines(site_inputs),
    ]

    summary_path.write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8",
    )

    return summary_path


def ask_to_download():
    """Return "yes", "no", or "change" (to fix an earlier answer)."""
    choices = {
        "": "yes", "y": "yes", "yes": "yes",
        "n": "no", "no": "no",
        "c": "change", "change": "change",
    }

    while True:
        answer = input(
            "Download? Y = yes, n = no, c = change answers: "
        ).strip().lower()

        if answer in choices:
            return choices[answer]

        print("  please answer y, n, or c")


def main(argv=None):
    parser = build_parser()
    arguments = parser.parse_args(argv)
    interactive = sys.stdin.isatty()

    try:
        surface_stations = load_surface_stations(SURFACE_DATA_FILE)
        settings = collect_settings(
            arguments,
            surface_stations,
            interactive,
        )

        while True:
            print("\nChecking which stations have data...")

            try:
                plan = plan_site_inputs(
                    (settings["latitude"], settings["longitude"]),
                    settings["first_year"],
                    settings["last_year"],
                    settings["surface_station_count"],
                    settings["upper_air_station_count"],
                    surface_format=settings["surface_format"],
                )
            except ValueError as error:
                # At a prompt, a mistyped answer can be fixed instead
                # of starting over.
                if not interactive:
                    raise

                print(f"  {error}")
                answer = "change"
            else:
                print()
                print("\n".join(plan_lines(plan, settings)))
                print()

                if not interactive or arguments.yes:
                    break

                answer = ask_to_download()

            if answer == "yes":
                break

            if answer == "no":
                print("Nothing downloaded.")
                return 0

            print("\nPress Enter to keep an answer, or type a new one.")
            settings = collect_settings(
                arguments,
                surface_stations,
                interactive,
                previous=settings,
            )

        print("Downloading and checking files...")
        site_inputs = download_site_inputs(
            plan,
            settings["output_directory"],
            settings["terrain_radius_km"],
            show_progress=True,
        )
        summary_path = write_run_summary(settings, site_inputs)

    except (ValueError, FileNotFoundError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    except requests.RequestException as error:
        print(
            f"Error: could not reach a data server ({error}). "
            f"Files already downloaded are kept; run the same "
            f"command again to continue.",
            file=sys.stderr,
        )
        return 1

    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.", file=sys.stderr)
        return 130

    print(f"\nDone. Files saved to {settings['output_directory']}")
    print(f"Settings and stations are recorded in {summary_path.name}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
