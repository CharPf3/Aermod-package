"""Coordinate weather-station and terrain downloads for one site.

A run has two stages. Planning ranks stations and confirms that NOAA
has a file for every requested year, without downloading anything.
Downloading then fetches, checks, and renames each file, replacing any
station whose files turn out to be incomplete.
"""

from datetime import date
from itertools import chain
from pathlib import Path
import shutil

from .station_search import (
    SURFACE_DATA_FILE,
    find_nearest_station,
    load_surface_stations,
)
from .surface_data import (
    build_ghcnh_file,
    find_isd_file,
    load_isd_filenames,
    validate_ghcnh_contents,
    validate_isd_contents,
    validate_isd_download,
)
from .upper_air_data import (
    UPPER_AIR_STATION_FILE,
    load_upper_air_stations,
    build_upper_air_file,
    extract_upper_air_years,
    validate_upper_air_download,
)
from .terrain_data import (
    create_terrain_bounding_box,
    download_terrain_data,
    inspect_terrain_file,
)


from .file_download import download_file, remote_file_exists

from .file_extraction import extract_archive


SURFACE_FORMATS = ("ghcnh", "isd")

# NOAA stopped updating ISD in August 2025.
ISD_LAST_FULL_YEAR = 2024


def format_station_name(station_name):
    """Create a short station name for a filename."""
    short_name = station_name.split("/")[0]
    short_name = short_name.split(";")[0]

    # Drop apostrophes first so "Int'l" becomes "Intl", not "IntL".
    short_name = short_name.replace("'", "")

    return "".join(
        character
        for character in short_name.title()
        if character.isalnum()
    )


def check_requested_years(
    first_year,
    last_year,
    surface_format,
):
    """Return the requested years, or raise if any cannot be complete."""
    if surface_format not in SURFACE_FORMATS:
        raise ValueError(
            "surface_format must be 'ghcnh' or 'isd'"
        )

    if first_year > last_year:
        raise ValueError(
            "The first year must not be after the last year"
        )

    current_year = date.today().year

    if last_year >= current_year:
        raise ValueError(
            f"{last_year} is not over yet; the latest complete "
            f"year is {current_year - 1}"
        )

    if (
        surface_format == "isd"
        and last_year > ISD_LAST_FULL_YEAR
    ):
        raise ValueError(
            f"ISD stops in August 2025, so it covers only "
            f"{ISD_LAST_FULL_YEAR} and earlier; use GHCNh for "
            f"later years"
        )

    return list(range(first_year, last_year + 1))


# Surface-data selection and download
def find_surface_files(
    station,
    years,
    surface_format,
    isd_filenames,
):
    """Return each year's filename and URL, or None if any is missing."""
    surface_files = {}

    for year in years:
        if surface_format == "ghcnh":
            filename, file_url = build_ghcnh_file(
                station["ghcnh_id"],
                year,
            )

            if not remote_file_exists(file_url):
                return None

        else:
            try:
                filename, file_url = find_isd_file(
                    station["wban"],
                    year,
                    isd_filenames[year],
                )
            except FileNotFoundError:
                return None

        surface_files[year] = (filename, file_url)

    return surface_files


def iter_available_surface_stations(
    facility_coordinates,
    stations,
    years,
    surface_format,
    skipped_stations,
):
    """Yield the nearest stations that have a file for every year.

    Stations without one are added to skipped_stations.
    """
    ranked_stations = find_nearest_station(
        facility_coordinates,
        stations,
        station_count=len(stations),
    )

    # ISD has no direct URL per file, so list each year's folder once.
    isd_filenames = {}

    if surface_format == "isd":
        isd_filenames = {
            year: load_isd_filenames(year)
            for year in years
        }

    for station in ranked_stations:
        surface_files = find_surface_files(
            station,
            years,
            surface_format,
            isd_filenames,
        )

        if surface_files is None:
            skipped_station = station.copy()
            skipped_station["reason"] = (
                "no file for every requested year"
            )
            skipped_stations.append(skipped_station)
            continue

        available_station = station.copy()
        available_station["surface_files"] = surface_files

        yield available_station


def prepare_surface_station(
    station,
    rank,
    years,
    surface_format,
    download_directory,
    aermet_directory,
    show_progress=False,
):
    """Download, check, and rename every year for one surface station."""
    station_name = format_station_name(
        station["station_name"]
    )
    prepared_station = station.copy()
    prepared_station["rank"] = rank
    prepared_station["prepared_paths"] = {}

    try:
        for year in years:
            filename, file_url = (
                station["surface_files"][year]
            )
            downloaded_path = download_file(
                file_url,
                download_directory,
                show_progress=show_progress,
            )
            prepared_stem = (
                f"{rank:02d}_"
                f"{station['wban']}_"
                f"{station_name}_"
                f"{year}"
            )

            if surface_format == "ghcnh":
                validate_ghcnh_contents(
                    downloaded_path,
                    station["ghcnh_id"],
                    year,
                )
                prepared_path = (
                    aermet_directory
                    / f"{prepared_stem}.psv"
                )
                aermet_directory.mkdir(
                    parents=True,
                    exist_ok=True,
                )
                shutil.copyfile(
                    downloaded_path,
                    prepared_path,
                )

            else:
                validate_isd_download(downloaded_path)
                prepared_path = extract_archive(
                    downloaded_path,
                    aermet_directory
                    / f"{prepared_stem}.txt",
                )
                validate_isd_contents(
                    prepared_path,
                    filename.split("-", 1)[0],
                    station["wban"],
                    year,
                )

            prepared_station["prepared_paths"][year] = (
                prepared_path
            )

    except ValueError:
        # Leave no files behind from a station that will be replaced.
        for prepared_path in (
            prepared_station["prepared_paths"].values()
        ):
            prepared_path.unlink(missing_ok=True)
        raise

    return prepared_station


def prepare_surface_stations(
    plan,
    download_directory,
    aermet_directory,
    show_progress=False,
):
    """Prepare the planned stations, replacing any with incomplete data."""
    station_count = plan["surface_station_count"]
    prepared_stations = []

    candidates = chain(
        plan["surface_stations"],
        plan["surface_candidates"],
    )

    for station in candidates:
        if len(prepared_stations) == station_count:
            break

        if show_progress:
            print(
                f"Surface station {len(prepared_stations) + 1} "
                f"of {station_count}: {station['station_name']}, "
                f"{station['state']}"
            )

        try:
            prepared_station = prepare_surface_station(
                station,
                len(prepared_stations) + 1,
                plan["years"],
                plan["surface_format"],
                download_directory,
                aermet_directory,
                show_progress=show_progress,
            )
        except ValueError as error:
            if show_progress:
                print(f"    Skipped: {error}; trying the next nearest")

            skipped_station = station.copy()
            skipped_station["reason"] = str(error)
            plan["skipped_surface_stations"].append(
                skipped_station
            )
            continue

        prepared_stations.append(prepared_station)

    if len(prepared_stations) < station_count:
        raise ValueError(
            f"Only {len(prepared_stations)} surface stations "
            f"have complete data for every requested year"
        )

    return prepared_stations


# Upper-air selection and download
def prepare_upper_air_station(
    station,
    rank,
    years,
    download_directory,
    aermet_directory,
    show_progress=False,
):
    """Download one IGRA archive and split out the requested years."""
    filename, file_url = build_upper_air_file(
        station["igra_id"]
    )
    downloaded_path = download_file(
        file_url,
        download_directory,
        show_progress=show_progress,
    )

    validate_upper_air_download(downloaded_path)

    if show_progress:
        print(
            f"    Writing {years[0]}-{years[-1]} from the station's "
            f"full record..."
        )

    station_name = format_station_name(
        station["station_name"]
    )
    prepared_paths = {
        year: (
            aermet_directory
            / (
                f"{rank:02d}_"
                f"{station['igra_id']}_"
                f"{station_name}_"
                f"{year}.txt"
            )
        )
        for year in years
    }

    try:
        sounding_counts = extract_upper_air_years(
            downloaded_path,
            station["igra_id"],
            prepared_paths,
        )
    except ValueError:
        for prepared_path in prepared_paths.values():
            prepared_path.unlink(missing_ok=True)
        raise

    prepared_station = station.copy()
    prepared_station["rank"] = rank
    prepared_station["filename"] = filename
    prepared_station["prepared_paths"] = prepared_paths
    prepared_station["sounding_counts"] = sounding_counts

    return prepared_station


def prepare_upper_air_stations(
    plan,
    download_directory,
    aermet_directory,
    show_progress=False,
):
    """Prepare the nearest upper-air stations with every year present."""
    station_count = plan["upper_air_station_count"]
    prepared_stations = []

    for station in plan["upper_air_candidates"]:
        if len(prepared_stations) == station_count:
            break

        if show_progress:
            print(
                f"Upper-air station {len(prepared_stations) + 1} "
                f"of {station_count}: {station['station_name']}"
            )

        try:
            prepared_station = prepare_upper_air_station(
                station,
                len(prepared_stations) + 1,
                plan["years"],
                download_directory,
                aermet_directory,
                show_progress=show_progress,
            )
        except ValueError as error:
            if show_progress:
                print(f"    Skipped: {error}; trying the next nearest")

            skipped_station = station.copy()
            skipped_station["reason"] = str(error)
            plan["skipped_upper_air_stations"].append(
                skipped_station
            )
            continue

        prepared_stations.append(prepared_station)

    if len(prepared_stations) < station_count:
        raise ValueError(
            f"Only {len(prepared_stations)} upper-air stations "
            f"have soundings for every requested year"
        )

    return prepared_stations


def name_terrain_files(terrain_files):
    """Replace the terrain library's hash names with readable ones."""
    terrain_files = [Path(terrain_file) for terrain_file in terrain_files]
    named_files = []

    for number, terrain_file in enumerate(terrain_files, start=1):
        # Large areas can arrive as several files; number only those.
        suffix = "" if len(terrain_files) == 1 else f"_{number}"
        named_file = terrain_file.with_name(f"terrain_10m{suffix}.tif")
        terrain_file.replace(named_file)
        named_files.append(named_file)

    return named_files


def download_site_terrain(
    facility_coordinates,
    destination_directory,
    distance_km=75,
):
    """Download and inspect terrain surrounding one facility."""
    bounding_box = create_terrain_bounding_box(
        facility_coordinates,
        distance_km,
    )

    # Clear files from an earlier run so a smaller area cannot leave
    # an extra numbered file behind.
    destination_directory = Path(destination_directory)

    for old_file in destination_directory.glob("terrain_10m*.tif"):
        old_file.unlink()

    terrain_files = name_terrain_files(
        download_terrain_data(
            bounding_box,
            destination_directory,
            resolution=10,
        )
    )

    terrain_file_details = []

    for terrain_file in terrain_files:
        file_details = inspect_terrain_file(
            terrain_file
        )
        terrain_file_details.append(
            file_details
        )

    return bounding_box, terrain_file_details


def plan_site_inputs(
    facility_coordinates,
    first_year,
    last_year,
    surface_station_count,
    upper_air_station_count,
    surface_format="ghcnh",
):
    """Choose stations that have files for every year, without downloading."""
    if surface_station_count < 1 or upper_air_station_count < 1:
        raise ValueError(
            "Station counts must be at least 1"
        )

    years = check_requested_years(
        first_year,
        last_year,
        surface_format,
    )

    surface_stations = load_surface_stations(
        SURFACE_DATA_FILE
    )
    skipped_surface_stations = []

    surface_candidates = iter_available_surface_stations(
        facility_coordinates,
        surface_stations,
        years,
        surface_format,
        skipped_surface_stations,
    )

    # Take the nearest few now; the rest stay available as replacements.
    planned_surface_stations = []

    for station in surface_candidates:
        planned_surface_stations.append(station)

        if len(planned_surface_stations) == surface_station_count:
            break

    if len(planned_surface_stations) < surface_station_count:
        raise ValueError(
            f"Only {len(planned_surface_stations)} surface stations "
            f"have files for {years[0]}-{years[-1]}"
        )

    # The station list's period of record stands in for an
    # existence check, since each archive holds every year.
    upper_air_stations = load_upper_air_stations(
        UPPER_AIR_STATION_FILE,
        first_year,
        last_year,
    )
    upper_air_candidates = find_nearest_station(
        facility_coordinates,
        upper_air_stations,
        station_count=len(upper_air_stations),
    )

    if len(upper_air_candidates) < upper_air_station_count:
        raise ValueError(
            f"Only {len(upper_air_candidates)} upper-air stations "
            f"cover {years[0]}-{years[-1]}"
        )

    return {
        "facility_coordinates": facility_coordinates,
        "years": years,
        "surface_format": surface_format,
        "surface_station_count": surface_station_count,
        "upper_air_station_count": upper_air_station_count,
        "surface_stations": planned_surface_stations,
        "surface_candidates": surface_candidates,
        "skipped_surface_stations": skipped_surface_stations,
        "upper_air_stations": (
            upper_air_candidates[:upper_air_station_count]
        ),
        "upper_air_candidates": upper_air_candidates,
        "skipped_upper_air_stations": [],
    }


def download_site_inputs(
    plan,
    output_directory,
    terrain_radius_km,
    show_progress=False,
):
    """Download, check, and organize every input in a plan."""
    output_directory = Path(output_directory)

    # Raw downloads wait here until each is checked and copied into
    # AERMET; if a run stops partway, a retry reuses what finished.
    download_directory = (
        output_directory
        / "downloads"
    )

    aermet_directory = (
        output_directory
        / "AERMET"
    )

    terrain_directory = (
        output_directory
        / "terrain"
    )

    surface_stations = prepare_surface_stations(
        plan,
        download_directory,
        aermet_directory,
        show_progress=show_progress,
    )

    upper_air_stations = prepare_upper_air_stations(
        plan,
        download_directory,
        aermet_directory,
        show_progress=show_progress,
    )

    # The terrain library reports no progress, so only bracket it.
    if show_progress:
        print(
            "Terrain: downloading elevation tiles "
            "(large areas can take several minutes)..."
        )

    terrain_bounding_box, terrain_file_details = (
        download_site_terrain(
            plan["facility_coordinates"],
            terrain_directory,
            distance_km=terrain_radius_km,
        )
    )

    if show_progress:
        print("    done")

    # Everything AERMET needs is now in its own folder.
    shutil.rmtree(download_directory, ignore_errors=True)

    return {
        "years": plan["years"],
        "surface_format": plan["surface_format"],
        "skipped_surface_stations": (
            plan["skipped_surface_stations"]
        ),
        "skipped_upper_air_stations": (
            plan["skipped_upper_air_stations"]
        ),
        "surface_stations": surface_stations,
        "upper_air_stations": upper_air_stations,
        "terrain_radius_km": terrain_radius_km,
        "terrain_bounding_box": terrain_bounding_box,
        "terrain_files": terrain_file_details,
    }


def site_summary_lines(site_inputs):
    """Describe what was selected and where each file was saved."""
    lines = ["Surface stations:"]

    for station in site_inputs["skipped_surface_stations"]:
        lines.append(
            f"   Skipped {station['station_name']}, "
            f"{station['state']}: {station['reason']}"
        )

    for station in site_inputs["surface_stations"]:
        lines.append(
            f"{station['rank']}. "
            f"{station['station_name']}, "
            f"{station['state']}: "
            f"{station['distance_miles']:.1f} miles "
            f"(WBAN {station['wban']})"
        )

        for prepared_path in station["prepared_paths"].values():
            lines.append(f"   {prepared_path}")

    lines.append("")
    lines.append("Upper-air stations:")

    for station in site_inputs["skipped_upper_air_stations"]:
        lines.append(
            f"   Skipped {station['station_name']}: "
            f"{station['reason']}"
        )

    for station in site_inputs["upper_air_stations"]:
        lines.append(
            f"{station['rank']}. "
            f"{station['station_name']}: "
            f"{station['distance_miles']:.1f} miles "
            f"({station['igra_id']})"
        )

        for year, prepared_path in (
            station["prepared_paths"].items()
        ):
            lines.append(
                f"   {prepared_path} "
                f"({station['sounding_counts'][year]} soundings)"
            )

    west, south, east, north = site_inputs["terrain_bounding_box"]

    lines.append("")
    lines.append("Terrain (10 m detail):")

    for file_details in site_inputs["terrain_files"]:
        lines.append(f"   {file_details['file_path']}")

    # Four decimal places is about 10 m, the same as the terrain detail.
    lines.append(
        f"   Covers longitude {west:.4f} to {east:.4f}, "
        f"latitude {south:.4f} to {north:.4f}"
    )

    return lines


if __name__ == "__main__":
    # Temporary inputs until the command-line interface supplies them.
    facility_coordinates = (
        27.77,
        -97.50,
    )

    plan = plan_site_inputs(
        facility_coordinates,
        first_year=2024,
        last_year=2024,
        surface_station_count=2,
        upper_air_station_count=1,
    )

    # Save into the folder the command is run from, never inside the
    # installed package.
    site_inputs = download_site_inputs(
        plan,
        Path.cwd() / "downloads",
        # Use 5 km while testing; the intended full distance is 75 km.
        terrain_radius_km=5,
    )

    print("\n".join(site_summary_lines(site_inputs)))
