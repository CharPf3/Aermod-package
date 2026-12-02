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
    download_site_inputs,
    format_station_name,
    plan_site_inputs,
    site_summary_lines,
)


# Every U.S. site is well within this distance of a listed station, so
# anything farther is outside the area the station lists cover.
MAX_NEAREST_STATION_MILES = 250

SUMMARY_FILENAME = "run_summary.txt"

SURFACE_FORMAT_NAMES = {
    "ghcnh": "GHCNh",
    "isd": "ISD",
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


def parse_extent_km(text):
    extent_km = float(text)

    if extent_km <= 0:
        raise ValueError("the distance must be greater than 0 km")

    return extent_km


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


def estimate_terrain_megabytes(latitude, extent_km):
    """Estimate the 10 m terrain download for a square around a site."""
    # 10 m terrain is stored at 1/3 arc-second, 10,800 pixels per degree,
    # with 4 bytes per pixel.
    width_km = 2 * extent_km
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
        "--terrain-extent-km",
        type=as_argument_type(parse_extent_km),
        help=(
            "how far terrain reaches from the facility to each edge "
            "of a square, in km"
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
        default="ghcnh",
        help=(
            "GHCNh (default) works with AERMET 26135 and later; "
            "ISD is for older AERMET versions and covers 2024 and earlier"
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


def collect_settings(arguments, surface_stations, interactive):
    """Combine command-line options with answers to prompts."""
    if not interactive:
        missing = [
            option
            for option, value in (
                ("--lat", arguments.lat),
                ("--lon", arguments.lon),
                ("--years", arguments.years),
                ("--terrain-extent-km", arguments.terrain_extent_km),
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
        site = input("Site name (optional, Enter to skip): ").strip()

    latitude = arguments.lat
    longitude = arguments.lon

    while True:
        if latitude is None:
            latitude = ask("Facility latitude: ", parse_latitude)

        if longitude is None:
            longitude = ask("Facility longitude: ", parse_longitude)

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

    first_year, last_year = arguments.years or ask(
        "Years (e.g. 2020-2024): ",
        parse_years,
    )

    terrain_extent_km = arguments.terrain_extent_km or ask(
        "Terrain: how far from the facility to each edge of the "
        "square, in km: ",
        parse_extent_km,
    )

    surface_station_count = arguments.surface_stations or ask(
        "Number of surface stations: ",
        parse_station_count,
    )

    upper_air_station_count = arguments.upper_air_stations or ask(
        "Number of upper-air stations: ",
        parse_station_count,
    )

    settings = {
        "site": site or None,
        "latitude": latitude,
        "longitude": longitude,
        "first_year": first_year,
        "last_year": last_year,
        "terrain_extent_km": terrain_extent_km,
        "surface_station_count": surface_station_count,
        "upper_air_station_count": upper_air_station_count,
        "surface_format": arguments.surface_format,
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
        "--terrain-extent-km", f"{settings['terrain_extent_km']:g}",
        "--surface-stations", str(settings["surface_station_count"]),
        "--upper-air-stations", str(settings["upper_air_station_count"]),
        "--surface-format", settings["surface_format"],
        "--output", str(settings["output_directory"]),
        "--yes",
    ]

    return shlex.join(parts)


def settings_lines(settings):
    """Describe a run's settings in plain language."""
    extent_km = settings["terrain_extent_km"]
    site_label = settings["site"] or "(unnamed)"

    return [
        f"Site: {site_label} "
        f"({settings['latitude']}, {settings['longitude']})",
        f"Years: "
        f"{format_years(settings['first_year'], settings['last_year'])}",
        f"Surface data format: "
        f"{SURFACE_FORMAT_NAMES[settings['surface_format']]}",
        f"Terrain: {2 * extent_km:g} x {2 * extent_km:g} km square "
        f"centered on the facility ({extent_km:g} km to each edge), "
        f"10 m detail",
        f"Output folder: {settings['output_directory']}",
    ]


def plan_lines(plan, settings):
    """Describe the planned stations and download before confirming."""
    lines = settings_lines(settings)
    lines.append("")
    lines.append("Surface stations (nearest with files for every year):")

    for rank, station in enumerate(plan["surface_stations"], start=1):
        lines.append(
            f"  {rank}. {station['station_name']}, {station['state']}: "
            f"{station['distance_miles']:.1f} miles "
            f"(WBAN {station['wban']})"
        )

    for station in plan["skipped_surface_stations"]:
        lines.append(
            f"     Skipped {station['station_name']}, "
            f"{station['state']}: {station['reason']}"
        )

    lines.append("Upper-air stations:")

    for rank, station in enumerate(plan["upper_air_stations"], start=1):
        lines.append(
            f"  {rank}. {station['station_name']}: "
            f"{station['distance_miles']:.1f} miles "
            f"({station['igra_id']})"
        )

    terrain_megabytes = estimate_terrain_megabytes(
        settings["latitude"],
        settings["terrain_extent_km"],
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


def confirm(prompt):
    answer = input(prompt).strip().lower()

    return answer in ("", "y", "yes")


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

        print("\nChecking which stations have data...")
        plan = plan_site_inputs(
            (settings["latitude"], settings["longitude"]),
            settings["first_year"],
            settings["last_year"],
            settings["surface_station_count"],
            settings["upper_air_station_count"],
            surface_format=settings["surface_format"],
        )

        print()
        print("\n".join(plan_lines(plan, settings)))
        print()

        if (
            interactive
            and not arguments.yes
            and not confirm("Download? [Y/n] ")
        ):
            print("Nothing downloaded.")
            return 0

        print("Downloading and checking files...")
        site_inputs = download_site_inputs(
            plan,
            settings["output_directory"],
            settings["terrain_extent_km"],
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

    print()
    print("\n".join(site_summary_lines(site_inputs)))
    print(f"\nSettings and file list saved to {summary_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
