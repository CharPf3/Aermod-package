"""Load NOAA IGRA upper-air stations and split their data by year."""

from contextlib import ExitStack
import io
from pathlib import Path
from zipfile import BadZipFile, ZipFile

UPPER_AIR_STATION_FILE = (
    Path(__file__).parent
    / "station_data"
    / "igra2-station-list.txt"
)

IGRA_DATA_BASE_URL = (
    "https://www.ncei.noaa.gov/data/"
    "integrated-global-radiosonde-archive/"
    "access/data-por"
)


def load_upper_air_stations(
    file_path,
    first_year,
    last_year,
):
    """Load U.S. IGRA stations whose records span the requested years."""
    first_year = int(first_year)
    last_year = int(last_year)
    stations = []

    with file_path.open(
        mode="r",
        encoding="utf-8",
    ) as station_file:

        # IGRA records are fixed-width, so fields use column positions.
        for line in station_file:
            igra_id = line[0:11].strip()

            # The initial package scope is U.S. upper-air stations.
            if not igra_id.startswith("US"):
                continue

            start_year = int(
                line[72:76]
            )
            end_year = int(
                line[77:81]
            )

            # Period-of-record filtering happens before distance ranking.
            if not (
                start_year <= first_year
                and last_year <= end_year
            ):
                continue

            station = {
                "igra_id": igra_id,
                "latitude": float(
                    line[12:20]
                ),
                "longitude": float(
                    line[21:30]
                ),
                "elevation_m": float(
                    line[31:37]
                ),
                "state": line[38:40].strip(),
                # "PITTSBURGH/GREATER PITTSBURGH" becomes "Pittsburgh";
                # the state is kept separately, as for surface stations.
                "station_name": (
                    line[41:71]
                    .split("/")[0]
                    .split(";")[0]
                    .strip()
                    .title()
                ),
                "start_year": start_year,
                "end_year": end_year,
                "observation_count": int(
                    line[82:88]
                ),
            }

            stations.append(station)

    return stations


def build_upper_air_file(igra_id):
    """Return the IGRA archive filename and URL."""
    igra_id = str(igra_id).strip().upper()

    filename = (
        f"{igra_id}-data.txt.zip"
    )

    file_url = (
        f"{IGRA_DATA_BASE_URL}/"
        f"{filename}"
    )

    return filename, file_url


def validate_upper_air_download(file_path):
    """Confirm that a downloaded file is a usable ZIP archive."""
    file_path = Path(file_path)

    if not file_path.is_file():
        raise FileNotFoundError(
            f"Downloaded file does not exist: "
            f"{file_path}"
        )

    if file_path.stat().st_size == 0:
        raise ValueError(
            f"Downloaded file is empty: "
            f"{file_path.name}"
        )

    try:
        with ZipFile(file_path) as archive:
            archive_members = archive.namelist()

            if not archive_members:
                raise ValueError(
                    f"ZIP archive contains no files: "
                    f"{file_path.name}"
                )

            damaged_member = archive.testzip()

    except (
        BadZipFile,
        OSError,
    ) as error:
        raise ValueError(
            f"Downloaded file is not a valid ZIP: "
            f"{file_path.name}"
        ) from error

    if damaged_member is not None:
        raise ValueError(
            f"Damaged file inside ZIP: "
            f"{damaged_member}"
        )

    return file_path


def extract_upper_air_years(
    archive_path,
    igra_id,
    year_paths,
):
    """Split an IGRA archive into one file per requested year.

    IGRA archives hold a station's whole period of record, so only
    the requested years are written. Returns soundings per year.
    """
    archive_path = Path(archive_path)
    expected_station = str(igra_id).strip().upper()
    year_paths = {
        int(year): Path(path)
        for year, path in year_paths.items()
    }
    sounding_counts = dict.fromkeys(year_paths, 0)
    last_year = max(year_paths)

    with ZipFile(archive_path) as archive:
        files = [
            member
            for member in archive.infolist()
            if not member.is_dir()
        ]

        if len(files) != 1:
            raise ValueError(
                "ZIP archive must contain exactly one file"
            )

        with ExitStack() as stack:
            source = io.TextIOWrapper(
                stack.enter_context(archive.open(files[0])),
                encoding="ascii",
            )

            destinations = {}

            for year, path in year_paths.items():
                path.parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )
                destinations[year] = stack.enter_context(
                    path.open(
                        mode="w",
                        encoding="ascii",
                        newline="",
                    )
                )

            destination = None

            # Each sounding starts with a header line such as
            # "#USM00072251 2024 01 01 00 ..." followed by its levels.
            for line in source:
                if line.startswith("#"):
                    if line[1:12] != expected_station:
                        raise ValueError(
                            f"Upper-air archive does not match "
                            f"{expected_station}: {archive_path.name}"
                        )

                    year = int(line[13:17])

                    # Soundings are stored in time order.
                    if year > last_year:
                        break

                    destination = destinations.get(year)

                    if destination is not None:
                        sounding_counts[year] += 1

                if destination is not None:
                    destination.write(line)

    missing_years = [
        str(year)
        for year, count in sorted(sounding_counts.items())
        if count == 0
    ]

    if missing_years:
        raise ValueError(
            f"Upper-air archive has no soundings for "
            f"{', '.join(missing_years)}: {archive_path.name}"
        )

    return sounding_counts


def validate_upper_air_contents(
    file_path,
    igra_id,
    year,
):
    """Confirm that extracted IGRA data contain the station and year."""
    file_path = Path(file_path)
    expected_header_start = (
        f"#{str(igra_id).strip().upper()} "
        f"{year} "
    )

    with file_path.open(
        mode="r",
        encoding="ascii",
    ) as upper_air_file:
        for line in upper_air_file:
            if line.startswith(
                expected_header_start
            ):
                return file_path

    raise ValueError(
        f"Prepared upper-air file does not contain "
        f"{igra_id} data for {year}: {file_path.name}"
    )


if __name__ == "__main__":
    # Temporary year; the future workflow will supply it.
    year = 2024

    upper_air_stations = (
        load_upper_air_stations(
            UPPER_AIR_STATION_FILE,
            year,
            year,
        )
    )

    print(
        f"Eligible U.S. stations for {year}: "
        f"{len(upper_air_stations)}"
    )

    glasgow = next(
        station
        for station in upper_air_stations
        if station["igra_id"] == "USM00072768"
    )

    print(glasgow)
