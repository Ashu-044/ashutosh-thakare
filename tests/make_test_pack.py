"""
Build a *different* pack from the real one to check the checker is not tuned to it.

    python tests/make_test_pack.py <real-pack> <out-folder>
    cd /tmp && python <repo>/checker.py <out-folder>

It drops one station, removes one GPS file and plants new faults (listed in
<out-folder>/PLANTED.txt) on stations where the real pack had none.
"""
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

src, out = Path(sys.argv[1]), Path(sys.argv[2])
if out.exists():
    shutil.rmtree(out)
shutil.copytree(src, out)
planted = []

# fewer stations: drop S08 completely
st = pd.read_csv(out / "stations.csv")
st[st.station_id != "S08"].to_csv(out / "stations.csv", index=False)
(out / "data" / "S08.csv").unlink()
(out / "gps" / "S08.nmea").unlink()
planted.append("S08 removed from the pack (7 stations)")


def edit(sid, fn):
    p = out / "data" / f"{sid}.csv"
    d = pd.read_csv(p)
    d = fn(d)
    d.to_csv(p, index=False)


t = lambda d: pd.to_datetime(d.timestamp_utc)

# S01: logger clock jumps 1 h AHEAD on 10 Mar 12:00 (data and GPS logger stamps both shift)
def s01(d):
    m = t(d) >= "2025-03-10 12:00"
    d.loc[m, "timestamp_utc"] = (t(d)[m] + pd.Timedelta("1h")).dt.strftime("%Y-%m-%d %H:%M")
    return d
edit("S01", s01)
g = (out / "gps" / "S01.nmea").read_text().splitlines()
new = []
for line in g:
    lt, rest = line.split(",", 1)
    ts = pd.Timestamp(lt)
    if ts >= pd.Timestamp("2025-03-10 12:00"):
        ts += pd.Timedelta("1h")
    new.append(ts.strftime("%Y-%m-%d %H:%M:%S") + "," + rest)
(out / "gps" / "S01.nmea").write_text("\n".join(new) + "\n")
planted.append("S01 clock 1 h ahead from 2025-03-10 12:00 UTC -> correct -1 h")

# S03: pressure drops 3 hPa from 20 Mar 09:00
def s03(d):
    m = t(d) >= "2025-03-20 09:00"
    d.loc[m, "pressure_hpa"] = (d.loc[m, "pressure_hpa"] - 3.0).round(1)
    return d
edit("S03", s03)
planted.append("S03 pressure -3.0 hPa from 2025-03-20 09:00 -> correct +3")

# S02: wind logged in mph from 5 Mar 18:00
def s02(d):
    m = t(d) >= "2025-03-15 18:00"
    d.loc[m, "wind_kmh"] = (d.loc[m, "wind_kmh"] / 1.609).round(1)
    return d
edit("S02", s02)
planted.append("S02 wind in mph from 2025-03-15 18:00 -> correct x1.609")

# S05: anemometer frozen (0) for two windy days
def s05(d):
    m = (t(d) >= "2025-03-17 00:00") & (t(d) < "2025-03-19 00:00")
    d.loc[m, "wind_kmh"] = 0.0
    return d
edit("S05", s05)
planted.append("S05 wind 0 from 2025-03-17 00:00 to 2025-03-18 23:50 -> exclude")

# S06: temperature +2.5 C all hours from 1 Apr
def s06(d):
    m = t(d) >= "2025-04-01 12:00"
    d.loc[m, "temp_c"] = (d.loc[m, "temp_c"] + 2.5).round(1)
    return d
edit("S06", s06)
planted.append("S06 temp +2.5 C from 2025-04-01 12:00 (plus the real 6 h clock error) -> exclude")

# S07: no GPS file, one rain dump on a dry day
(out / "gps" / "S07.nmea").unlink()
def s07(d):
    m = d.timestamp_utc == "2025-03-11 20:00"
    d.loc[m, "rain_mm"] = 9.4
    return d
edit("S07", s07)
planted.append("S07 GPS file removed; 9.4 mm rain dump at 2025-03-11 20:00 -> exclude")

(out / "PLANTED.txt").write_text("\n".join(planted) + "\n")
print("\n".join(planted))
