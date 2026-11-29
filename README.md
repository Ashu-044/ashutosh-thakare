Ashutosh Thakare

ashutoshthakare04@gmail.com

Video: https://drive.google.com/file/d/1SnkzlZQnDXcXX7fny-KBovVXJpV-IxId/view?usp=sharing

Run: `python checker.py <path-to-data-pack>`

# Ridgeline network checker

Reads a data pack (`stations.csv`, `data/Sxx.csv`, `gps/Sxx.nmea`, optional `maintenance_log.md`) and writes `flags.csv` into the folder you run it from. It needs Python 3.10 or newer with `pandas` and `numpy` (`pip install pandas numpy`). It takes about 7 seconds on the 8-station pack.

| File | What it is |
|---|---|
| `checker.py` | the checker (one file) |
| `flags.csv` | its output for the pack I was given |
| `report.html` / `report.pdf` | the network health report for the coordinator (A4, 2 pages) |
| `DECISIONS.md` | my decisions, in my own words |
| `tests/make_test_pack.py` | builds a different pack (one station dropped, one GPS file removed, six new faults planted) to check the checker isn't tuned to this pack |
| `ai_logs/` | full exports of my AI chats |

The data pack itself is not in this repo (see `.gitignore`).

## What each check does

Nothing is tied to a station id or a date. Every check uses only the data, the GPS sentences and the other stations.

**Timeline (per station)**
- *Duplicated rows:* rows with an identical timestamp and identical values are dropped (`correct`), so rain and sunshine aren't counted twice.
- *Logger clock vs GPS:* for each `$GPRMC` with a valid fix and a good checksum, the checker takes logger time minus GPS time. The data file is cut wherever the time step isn't one interval, and each piece gets the offset that most GPS sentences inside it agree on. Offsets of 5 min or more are corrected (`correct`, rounded to the logging interval). Smaller ones are only noted.
- *Conflicting duplicate timestamps* left after that are `exclude`.
- *Gaps* of 2 or more records are `exclude` on `all`, because daily totals for those days are incomplete.

**GPS / metadata**
- The median GPS position and height are compared with `stations.csv`. More than 0.5 km or 30 m apart gives a `metadata` `correct`.
- If more than 2 % of GPS sentences fail their checksum, the checker adds a `keep` note (the cable may be worth a look).

**Single-series checks**
- *Temperature spikes:* known sensor error codes (−40, 85, −999 …) that sit more than 8 °C from the ±1 h running median, or any jump of more than 16 °C from it.
- *Pressure spikes* of more than 5 hPa from the running median.
- *Stuck sensor:* the exact same value for at least 6 h (temperature, pressure), 12 h (humidity) or 3 h (daytime sunshine).
- *Humidity:* readings at or above 99 % without a break for more than 24 h count as a saturated or failed sensor. Readings above 100 % are always excluded.
- Physical range limits for wind, wind direction, rain and sunshine.

**Compared with the other stations** (median of the others at the same time). This runs twice: the second pass recomputes the reference after the faults found in the first pass are removed or corrected.
- *Pressure:* the others' pressure is brought to this station's height with the hypsometric equation, using their temperatures. A lasting step of more than 1.5 hPa (change-point test on hourly values, then refined to 10 min) gets `correct` by subtracting the step.
- *Wind:* daily ratio to the neighbours, then a change-point test. If the new ratio is within 12 % of a known unit factor (m/s↔km/h, mph, knots), the checker marks `correct` with that factor. Otherwise `exclude`. The time of the change is refined with a least-squares fit. Exact zeros for 12 h or more while the others average over 8 km/h count as a frozen anemometer.
- *Temperature:* first corrected for height (6.5 °C/km). Then, for each day, the checker takes the midday excess (sun high) minus the night excess. A lasting rise in that difference means the sun is heating the sensor, which a fixed offset can't fix, so it gets `exclude`. A plain all-hours offset change is also `exclude`.
- *Rain:* days with 0 mm while most others got rain (median 2 mm or more) are counted as missed. Two or more missed days, especially when followed by a dump of 5 mm or more in 10 minutes while it's dry everywhere else, means a blocked gauge (`exclude`). A single missed day with no dump is `keep`, a storm that missed the site.
- *Sunshine timing:* each week, the lag that best matches the sun's position (from the GPS-corrected coordinates). A lag of 40 min or more is flagged.

**Keep flags (odd but real)**
- A station far above or below the others (more than 700 m): its cold, damp, low-pressure readings are real.
- Short 100 % humidity spells during rain at a station whose humidity sensor had a fault, showing that the sensor recovered.

**Maintenance log:** a note on the start or end day of a flag is quoted in that flag's `note`. For the "sun is heating the sensor" check, which starts slowly, a note up to 7 days before the detected start is taken as the probable cause, and the flag is moved back to it.

All timestamps in `flags.csv` are true UTC, after the clock correction. The clock flag's note also gives the original logger stamps.

## Assumptions

- `timestamp_utc` marks the end of the interval. A station's "day" is its solar day (midnight = −longitude/15 h UTC).
- When the checker can't tell which side of a change is right, it treats the start of the record as correct.
- At least 4 stations are needed for the neighbour checks. With fewer, only the single-station checks run.

## What I did not get to / known limits

- Change times found only from the data are good to about ±1 day for wind and temperature (for S07 the log entry pins it). A change in the first ~4 days of a record has nothing to compare against, so it can't be detected.
- No humidity drift check, no wind-direction check (S07's direction after the new anemometer may be slightly rotated; the evidence is weak), and no sunshine soiling check.
- For 500 stations, the "median of all others" reference should become the nearest ~5 neighbours (see DECISIONS.md).
- The thresholds are hand-set from this one pack and the planted test faults, not tuned on labelled data.

## Test on a pack it has not seen

```
python tests/make_test_pack.py <real-pack> /tmp/testpack
cd /tmp && python <repo>/checker.py /tmp/testpack   # compare with /tmp/testpack/PLANTED.txt
```
It finds all six planted faults (clock 1 h ahead, −3 hPa pressure step, mph wind, frozen anemometer, +2.5 °C offset, rain dump), and the missing GPS file and missing station don't crash it. The mph change comes out about one day early.
