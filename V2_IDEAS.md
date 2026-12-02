# Ideas for version 2

Version 1 finds the nearest stations and downloads checked weather and
terrain files. These ideas are parked until it ships.

## Use a second upper-air station to fill gaps

Weather balloons are not launched every day, so a station's year can be
missing soundings (Pittsburgh 2022 has about 94% of a normal year).
AERMET 26135 can read a second upper-air station and use it to fill days
the first one missed ([EPA Model Change Bulletin 15][mcb15], item 4).

Open questions for the researcher:

- Should the tool flag a year with too few soundings, and at what level?
- Should it suggest two upper-air stations, so AERMET can fill the gaps?

[mcb15]: https://gaftp.epa.gov/aqmg/SCRAM/models/met/aermet/aermet_mcb15.pdf
