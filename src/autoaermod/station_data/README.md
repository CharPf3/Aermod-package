# Surface station data

## Purpose

`surface_stations.csv` supports the coordinate search for nearby surface weather stations. Each row represents one WBAN station identifier.

The CSV contains:

- `wban`: five-digit WBAN station identifier
- `ghcnh_id`: the station's identifier in NOAA's Global Historical Climatology Network hourly (GHCNh) data, described below
- `station_name`: station name shown to the user
- `state`: state or territory abbreviation
- `latitude`: station latitude in decimal degrees
- `longitude`: station longitude in decimal degrees

## Source

The station list and most coordinates were transcribed from the EPA document [Station Locations and 30-year Normals](https://www.epa.gov/sites/default/files/documents/STATION_LOCATIONS.PDF).

The PDF describes 237 climatological station locations but prints 241 WBAN identifiers because four entries pair stations together. This CSV keeps one row per WBAN so each identifier can be searched and checked for a requested year.

Coordinates are stored to the same two-decimal precision shown in the PDF, except for the documented Eureka entry below.

## Documented changes

Two coordinate decisions differ from the text printed in the PDF:

1. **Eureka, California (WBAN 24213):** The PDF lists Eureka as part of an Arcata/Eureka pair but does not print separate coordinates for Eureka. The CSV uses `40.81, -124.16`, rounded from the coordinates in [NOAA's ISD station history](https://www.ncei.noaa.gov/pub/data/noaa/isd-history.csv).
2. **Cedar City, Utah (WBAN 93129):** The PDF prints the longitude as positive `113.10`. The CSV uses `-113.10` because Cedar City is west of the prime meridian and NOAA's station history reports a negative longitude.

The following station-name cleanup does not change station identifiers or coordinates:

- Removed trailing pairing slashes from Arcata and Tallahassee.
- Combined the continued name `Wilkes-Barre/Scranton/Avoca` onto one line.
- Restored `Denver` to `Denver (Stapleton Int'l Airp)` (WBAN 23062), which had been transcribed as `(Stapleton Int'l Airp)` alone. NOAA's [ISD station history](https://www.ncei.noaa.gov/pub/data/noaa/isd-history.csv) lists WBAN 23062 as a Denver station.
- Replaced curly apostrophes with plain apostrophes for consistent text encoding.

## GHCNh identifiers

NOAA stopped updating its Integrated Surface Dataset (ISD) in August 2025 and replaced it with GHCNh, which also includes past years. AERMET reads GHCNh starting with version 26135 (May 2026) and still reads ISD, so autoaermod uses ISD for years through 2024 and GHCNh only when the years include 2025 or later.

GHCNh names National Weather Service stations with a country code, `W000`, and the WBAN, so the `ghcnh_id` column is built from each row's WBAN:

- U.S. states: `US` (Corpus Christi, WBAN 12924, is `USW00012924`)
- Puerto Rico: `RQ` (San Juan is `RQW00011641`)
- Guam: `GQ` (Guam is `GQW00041415`)

On December 1, 2026, every identifier was checked against NOAA's [GHCNh station list](https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/doc/ghcnh-station-list.txt). All match except **Boulder/Denver (WBAN 94018)**, which has no GHCNh record. The row is kept for ISD use, and GHCNh searches skip it because no file exists.

## Limitation

Inclusion in this CSV does not guarantee that a station has data for every year. The download workflow checks that a file exists for each requested year before downloading, then rejects any file missing a month of observations.

# Upper-air station data

## Source

`igra2-station-list.txt` is an unchanged copy of the NOAA [IGRA Version 2 station inventory](https://www.ncei.noaa.gov/data/integrated-global-radiosonde-archive/doc/igra2-station-list.txt) supplied for this project. The project copy was added on July 22, 2026, and no station values were edited.

Each fixed-width record contains an IGRA station identifier, latitude, longitude, elevation, optional U.S. state, station name, first year, last year, and observation count. Because station names contain spaces and some international records do not contain a state, the parser uses the documented column positions rather than splitting a line at every space.

The first and last years describe the station's overall period of record. They are useful for initial filtering but do not guarantee that every sounding is available during every date inside that period. The workflow must still verify the selected station archive and requested year.
