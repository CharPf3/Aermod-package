# autoaermod

Gathers the weather and terrain files an AERMOD run needs, for one U.S.
facility, from NOAA and the USGS.

Normally this is an afternoon of clicking through NOAA's archives: find
the nearest airport with a full year of observations, find the nearest
weather-balloon station, download both, check that nothing is missing,
then pull elevation tiles for the area around the plant. `autoaermod`
does that from one command and writes down what it chose, so the run can
be documented later.

It stops where AERMOD's own preprocessors begin. The files it saves are
the inputs for AERMET (weather) and AERMAP (terrain); it does not run
them.

## What you need

- Python 3.12 or newer (the terrain library requires it)
- An internet connection
- Disk space: terrain is a few MB for a small area and a few hundred MB
  for a 75 km radius. Each upper-air station adds about 90 MB while it
  downloads, because NOAA only offers a station's whole history as one
  file. That temporary copy is deleted once the run succeeds.

## Install

If you only want to use the tool:

```
python -m venv venv
venv\Scripts\activate
pip install "git+https://github.com/CharPf3/Aermod-package.git@v0.1.0"
```

On macOS or Linux the second line is `source venv/bin/activate`. Drop
the `@v0.1.0` to install whatever is on `main` instead.

If you want the tests and the tutorial notebook too, clone it:

```
git clone https://github.com/CharPf3/Aermod-package.git
cd Aermod-package
python -m venv venv
venv\Scripts\activate
pip install .
```

The virtual environment is worth the extra two lines here: `rasterio` and
`seamless-3dep` bring their own compiled geospatial libraries, and
keeping them out of your system Python avoids a fight with any other GIS
install on the machine.

Check it worked:

```
autoaermod --version
```

## Using it

Run `autoaermod` with no arguments and it asks for what it needs:

```
$ autoaermod
Site name (optional, Enter to skip): Example Plant
Facility latitude: 27.77
Facility longitude: -97.50
Years (e.g. 2020-2024): 2024
Terrain radius around the facility, in km: 5
Number of surface stations: 1
Number of upper-air stations: 1

Checking which stations have data...

Site: Example Plant (27.77, -97.5)
Years: 2024
Surface data format: ISD (.txt files), readable by every AERMET version
Terrain: 5 km radius (10 x 10 km square), 10 m detail
Output folder: C:\work\ExamplePlant_2024

Surface stations (nearest with data for every year):
  1. Corpus Christi, TX: 0.0 miles (WBAN 12924)
Upper-air stations:
  1. Corpus Christi, TX: 0.7 miles (USM00072251)

Terrain download: about 4 MB
Any station found to be missing a month is replaced by the next nearest.

Download? Y = yes, n = no, c = change answers:
```

Nothing is downloaded before that question. Answering `c` re-asks every
question with your earlier answer as the default, so a mistyped
coordinate costs one line, not the whole run.

The same run as a single command, for a script or a batch of sites:

```
autoaermod --site "Example Plant" --lat 27.77 --lon -97.50 --years 2024 --terrain-radius-km 5 --surface-stations 1 --upper-air-stations 1 --yes
```

Every run writes that command into its summary file, so an old run can be
repeated exactly.

## What you get

```
ExamplePlant_2024/
  AERMET/
    01_12924_CorpusChristi_2024.txt          surface observations
    01_USM00072251_CorpusChristi_2024.txt    upper-air soundings
  terrain/
    terrain_10m.tif                          10 m elevation, GeoTIFF
  run_summary.txt                            settings, stations, repeat command
```

Filenames start with the station's rank by distance (`01` is the
nearest), then its NOAA ID, then the station name and year. A large
terrain area arrives as several numbered files (`terrain_10m_1.tif`, and
so on).

`run_summary.txt` records the coordinates, years, data format, every
station used, every station skipped and why, and the command that repeats
the run. It is meant to be the paper trail for a modeling file.

## Which surface format you get

NOAA stopped updating ISD in August 2025 and replaced it with GHCNh, and
AERMET only learned to read GHCNh in version 26135 (May 2026). So the
format depends on the years you ask for:

| Years you ask for | Format you get | AERMET you need |
| --- | --- | --- |
| 2024 and earlier | ISD (`.txt`) | any version |
| anything 2025 or later | GHCNh (`.psv`) | 26135 (May 2026) or newer |

A range gets one format throughout, chosen by its last year, so asking
for `2023-2025` gives GHCNh for all three years. The format is printed
before anything downloads, so an older AERMET is not a surprise at the
end. `--surface-format` overrides the choice; asking for ISD after 2024
is refused, because that data does not exist.

## What it checks

- The site is within 250 miles of a listed station. A positive longitude
  is the usual cause when it is not, and the tool offers the negative
  version.
- Every requested year is over. 2026 is refused during 2026.
- NOAA has a file for every station and year **before** anything
  downloads.
- Each downloaded file really covers the station and year it claims, with
  no month missing. A station that fails is dropped, the next nearest is
  used instead, and the skip and its reason go in the summary.

So a half-written or wrong-year file is never left behind for AERMET to
choke on. If the network drops mid-run, finished downloads are kept and
the same command picks up where it stopped.

## Options

| Option | What it does |
| --- | --- |
| `--site` | Name used for the output folder |
| `--lat`, `--lon` | Facility coordinates in decimal degrees (longitude is negative in the U.S.) |
| `--years` | One year (`2024`) or a range (`2020-2024`) |
| `--terrain-radius-km` | Radius around the facility; the download covers a square twice this wide, so everything inside the radius is included |
| `--surface-stations` | How many of the nearest surface stations to download |
| `--upper-air-stations` | How many of the nearest upper-air stations to download |
| `--surface-format` | `isd` or `ghcnh`; normally chosen from the years |
| `--output` | Folder to save into |
| `--yes` | Skip the confirmation question |

Leave out any required option and you are asked for it, so the two styles
mix freely. With no terminal attached (a scheduled job, a CI step)
nothing can be asked for, so every required option must be given there.

## Where the station lists come from

The 241 surface stations come from EPA's *Station Locations and 30-year
Normals*; the upper-air list is NOAA's IGRA v2 inventory. Both are
packaged with the tool, so there is nothing to set up.
`src/autoaermod/station_data/README.md` records every coordinate and name
correction made while transcribing them, and why.

Being on the list does not mean a station has data for a given year,
which is why the tool checks each year against NOAA before downloading.

## Tutorial

`notebooks/tutorial.ipynb` walks through installing, a station search
that downloads nothing, a small real run, and a look at what came back.

## Development

```
pip install -e ".[dev]"
pytest
```

58 tests and 30 subtests, no network needed: downloads and NOAA directory
listings are stubbed. They import `autoaermod` the way a user would, so
the package has to be installed before they run.

Worth knowing: an editable install reads the station lists straight from
`src/`, so it cannot catch a packaging mistake. A plain `pip install .`
into an empty environment can, which is the check to run before tagging
a release.

Version 2 ideas are parked in `V2_IDEAS.md`.

## Known rough edges

- Upper-air data costs a ~90 MB download even for a single year, because
  that is the only way NOAA publishes it. One year and ten years cost the
  same.
- The repeat command in `run_summary.txt` quotes paths in POSIX style. It
  pastes cleanly into PowerShell or bash; in `cmd.exe` the single quotes
  need swapping for double ones.
- The download progress bar redraws one line, which looks like noise when
  output is piped to a file. Harmless.
- U.S. sites only. The station lists do not cover anywhere else.

## License

Not licensed yet. This was built at The Holloway Group, so the licensing
question is theirs to answer first. Until a LICENSE file appears here the
default applies: the code is readable, but not reusable. Please ask
before using it.
