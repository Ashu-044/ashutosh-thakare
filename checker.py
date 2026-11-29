#!/usr/bin/env python3
"""
Ridgeline weather-network data checker.

Usage:
    python checker.py <path-to-data-pack>

Reads stations.csv, data/Sxx.csv, gps/Sxx.nmea and (optionally) maintenance_log.md
from the pack folder and writes flags.csv into the CURRENT folder.

Only needs pandas + numpy. Nothing is hard-coded to a station id or a date:
every check is driven by the data, the GPS sentences and the other stations.
See README.md for what each check does and the assumptions behind it.
"""
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

CHANNELS = ["temp_c", "rh_pct", "pressure_hpa", "wind_kmh", "wind_dir_deg", "rain_mm", "ghi_wm2"]
FMT = "%Y-%m-%d %H:%M"

# ---------------------------------------------------------------- thresholds
# Kept together so they are easy to argue about (see DECISIONS.md).
SENTINELS = {-40.0, 85.0, -99.9, -999.0, 999.0, -9999.0, 6999.0, -6999.0}
SPIKE_TEMP_C = 8.0          # jump away from the +-1 h running median
SPIKE_PRESS_HPA = 5.0
STUCK_HOURS = {"temp_c": 6, "pressure_hpa": 6, "rh_pct": 12, "ghi_wm2": 3}
SATURATED_RH_HOURS = 24     # RH >= 99 % non-stop for longer than this = wet / failed sensor
WIND_ZERO_HOURS = 12        # wind exactly 0 for this long while neighbours blow = frozen cups
CLOCK_MIN_OFFSET_MIN = 5    # logger vs GPS difference that we correct
GPS_POS_TOL_KM = 0.5
GPS_ELEV_TOL_M = 30
PRESS_SHIFT_HPA = 1.5
TEMP_SHIFT_C = 1.0
WIND_RATIO = 1.4            # factor change in wind vs neighbours
RAIN_REF_MM = 2.0           # neighbours' median daily rain for a "missed rain" day
RAIN_DUMP_MM = 5.0          # single 10-min value that is a dump, not rain
LAPSE = 0.0065              # K per m, standard atmosphere
UNIT_FACTORS = {            # known wrong-unit factors for wind (true/logged)
    3.6: "logger received m/s but stored it as km/h",
    1 / 3.6: "logger received km/h but treated it as m/s",
    1.609: "logger received mph but stored it as km/h",
    1.852: "logger received knots but stored it as km/h",
}


# ================================================================ loading
def load_stations(pack):
    st = pd.read_csv(pack / "stations.csv")
    st["station_id"] = st["station_id"].astype(str).str.strip()
    return st.set_index("station_id")


def nmea_checksum_ok(sentence):
    try:
        body, cs = sentence.strip()[1:].split("*", 1)
    except ValueError:
        return False
    x = 0
    for ch in body:
        x ^= ord(ch)
    return f"{x:02X}" == cs[:2].upper()


def ddmm(v, hemi):
    if not v:
        return np.nan
    v = float(v)
    deg = int(v // 100)
    val = deg + (v - deg * 100) / 60
    return -val if hemi in ("S", "W") else val


def load_gps(path):
    rows = []
    if not path.exists():
        return pd.DataFrame()
    for i, line in enumerate(path.read_text(errors="replace").splitlines()):
        if "," not in line:
            continue
        lt, sent = line.split(",", 1)
        ok = nmea_checksum_ok(sent)
        f = sent.split("*")[0].split(",")
        rec = dict(order=i, logger=pd.to_datetime(lt, errors="coerce"), ok=ok, typ=f[0][-3:])
        try:
            if f[0].endswith("RMC"):
                rec.update(status=f[2], lat=ddmm(f[3], f[4]), lon=ddmm(f[5], f[6]),
                           gps=pd.to_datetime(f[9] + f[1][:6], format="%d%m%y%H%M%S", errors="coerce"))
            elif f[0].endswith("GGA"):
                rec.update(status="A" if f[6] not in ("", "0") else "V",
                           lat=ddmm(f[2], f[3]), lon=ddmm(f[4], f[5]),
                           alt=float(f[9]) if f[9] else np.nan)
        except (IndexError, ValueError):
            rec["ok"] = False
        rows.append(rec)
    return pd.DataFrame(rows)


def load_maintenance(pack):
    """Very light parse: lines that start with a date and a station id."""
    p = pack / "maintenance_log.md"
    notes = []
    if p.exists():
        for line in p.read_text(errors="replace").splitlines():
            m = re.match(r"\s*(\d{4}-\d{2}-\d{2})\s+(S\w+)\s+(.*)", line)
            if m:
                notes.append((pd.Timestamp(m.group(1)), m.group(2), m.group(3).strip()))
    return notes


# ================================================================ helpers
class Flags:
    def __init__(self):
        self.rows = []

    def add(self, sid, ch, start, end, issue, action, note):
        self.rows.append(dict(station_id=sid, channel=ch,
                              start_utc=pd.Timestamp(start).strftime(FMT),
                              end_utc=pd.Timestamp(end).strftime(FMT),
                              issue=issue, action=action, note=note))


def runs(mask, max_gap=pd.Timedelta(0), step=pd.Timedelta("10min")):
    """Contiguous True runs of a boolean Series with a DatetimeIndex -> [(start, end, n)]."""
    idx = mask.index[mask.values]
    out = []
    if len(idx) == 0:
        return out
    s = p = idx[0]
    n = 1
    for t in idx[1:]:
        if t - p <= step + max_gap:
            p = t
            n += 1
        else:
            out.append((s, p, n))
            s = p = t
            n = 1
    out.append((s, p, n))
    return out


def same_value_runs(v, min_rows):
    """Runs of an identical value at least min_rows long -> [(start, end, value, n)]."""
    v = v.dropna()
    if v.empty:
        return []
    grp = (v != v.shift()).cumsum()
    out = []
    for _, g in v.groupby(grp):
        if len(g) >= min_rows:
            out.append((g.index[0], g.index[-1], g.iloc[0], len(g)))
    return out


def best_split(y, min_len):
    """One change in mean. Returns (index, shift, t) or None."""
    y = np.asarray(y, float)
    n = len(y)
    if n < 2 * min_len:
        return None
    cs = np.cumsum(y)
    cs2 = np.cumsum(y * y)
    best = None
    for k in range(min_len, n - min_len + 1):
        n1, n2 = k, n - k
        m1 = cs[k - 1] / n1
        m2 = (cs[-1] - cs[k - 1]) / n2
        sse = (cs2[k - 1] - n1 * m1 ** 2) + (cs2[-1] - cs2[k - 1] - n2 * m2 ** 2)
        sd = math.sqrt(max(sse, 1e-12) / (n - 2))
        t = abs(m2 - m1) / (sd * math.sqrt(1 / n1 + 1 / n2))
        if best is None or t > best[2]:
            best = (k, m2 - m1, t)
    return best


def ratio_split(y, x, min_len=6):
    """Where does y = r*x change its r? Least squares, two segments. Returns the first timestamp of the new segment."""
    d = pd.DataFrame({"y": y, "x": x}).dropna()
    if len(d) < 3 * min_len:
        return None
    yv, xv = d.y.values, d.x.values
    sxy, sxx, syy = np.cumsum(xv * yv), np.cumsum(xv * xv), np.cumsum(yv * yv)
    tot = lambda a, b, c: c - a * a / np.maximum(b, 1e-9)
    best, kbest = np.inf, None
    for k in range(min_len, len(d) - min_len):
        sse = tot(sxy[k - 1], sxx[k - 1], syy[k - 1]) + tot(sxy[-1] - sxy[k - 1], sxx[-1] - sxx[k - 1], syy[-1] - syy[k - 1])
        if sse < best:
            best, kbest = sse, k
    return d.index[kbest]


def segments(y, min_len, min_shift, min_t, depth=2):
    """Binary segmentation on a Series. Returns list of (start_label, end_label, mean)."""
    y = y.dropna()

    def rec(lo, hi, d):
        sub = y.iloc[lo:hi]
        if d == 0:
            return [(lo, hi)]
        bs = best_split(sub.values, min_len)
        if bs is None or abs(bs[1]) < min_shift or bs[2] < min_t:
            return [(lo, hi)]
        k = lo + bs[0]
        return rec(lo, k, d - 1) + rec(k, hi, d - 1)

    out = []
    for lo, hi in rec(0, len(y), depth):
        out.append((y.index[lo], y.index[hi - 1], float(y.iloc[lo:hi].mean())))
    return out


def solar_cosz(idx, lat, lon, interval_min=10):
    """Cosine of solar zenith at the middle of each interval (timestamps = interval end)."""
    t = idx - pd.Timedelta(minutes=interval_min / 2)
    doy = t.dayofyear.values
    hr = t.hour.values + t.minute.values / 60
    g = 2 * np.pi / 365 * (doy - 1 + (hr - 12) / 24)
    decl = (0.006918 - 0.399912 * np.cos(g) + 0.070257 * np.sin(g) - 0.006758 * np.cos(2 * g)
            + 0.000907 * np.sin(2 * g) - 0.002697 * np.cos(3 * g) + 0.00148 * np.sin(3 * g))
    eqt = 229.18 * (0.000075 + 0.001868 * np.cos(g) - 0.032077 * np.sin(g)
                    - 0.014615 * np.cos(2 * g) - 0.040849 * np.sin(2 * g))
    ha = np.radians((hr * 60 + eqt + 4 * lon) / 4 - 180)
    la = np.radians(lat)
    return pd.Series(np.sin(la) * np.sin(decl) + np.cos(la) * np.cos(decl) * np.cos(ha), index=idx)


def solar_day(idx, lon):
    """Label each timestamp with its local *solar* day (midnight = when the sun is lowest)."""
    return (idx + pd.Timedelta(hours=lon / 15)).normalize()


def full_days(series, lon, how="mean", min_frac=0.8, interval=10):
    """Aggregate to solar days, dropping days with less than min_frac of their records."""
    s = series.dropna()
    g = s.groupby(solar_day(s.index, lon))
    out = g.agg(how)
    return out[g.size() >= min_frac * 1440 / interval]


def solar_day_start(day, lon):
    return (day - pd.Timedelta(hours=lon / 15)).round("10min")


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


# ================================================================ per-station: GPS + timeline
def check_gps_metadata(sid, st_row, gps, flags, t0, t1):
    if gps.empty:
        flags.add(sid, "metadata", t0, t1, "no GPS file", "keep", "No GPS sentences, so the clock and position could not be checked.")
        return st_row["lat"], st_row["lon"]
    good = gps[gps.ok & (gps.status == "A")]
    bad_rate = 1 - gps.ok.mean()
    lat, lon = st_row["lat"], st_row["lon"]
    if len(good) >= 10:
        glat, glon = good.lat.median(), good.lon.median()
        d = haversine_km(st_row["lat"], st_row["lon"], glat, glon)
        if d > GPS_POS_TOL_KM:
            flags.add(sid, "metadata", t0, t1, "install-sheet position wrong", "correct",
                      f"stations.csv says {st_row['lat']:.4f},{st_row['lon']:.4f} but {len(good)} valid GPS fixes agree on "
                      f"{glat:.4f},{glon:.4f} ({d:.0f} km away); looks like a typo on the install sheet, use the GPS position.")
            lat, lon = glat, glon
        alt = good.alt.dropna() if "alt" in good else pd.Series(dtype=float)
        if len(alt) >= 5 and abs(alt.median() - st_row["elevation_m"]) > GPS_ELEV_TOL_M:
            flags.add(sid, "metadata", t0, t1, "install-sheet elevation wrong", "correct",
                      f"stations.csv says {st_row['elevation_m']:.0f} m, GPS altitude median is {alt.median():.0f} m; use GPS.")
    if bad_rate > 0.02:
        flags.add(sid, "metadata", t0, t1, "GPS sentences corrupted", "keep",
                  f"{bad_rate:.1%} of GPS sentences fail their checksum (network typical is under 1%); "
                  f"weather data unaffected, but the GPS cable or connector is worth a look.")
    return lat, lon


def gps_clock_segments(gps):
    """Logger-minus-GPS offset (s), segmented in file order."""
    r = gps[gps.ok & (gps.typ == "RMC") & (gps.status == "A")].dropna(subset=["gps", "logger"]).sort_values("order")
    if r.empty:
        return []
    off = (r.logger - r.gps).dt.total_seconds().values
    segs, start = [], 0
    for i in range(1, len(off)):
        if abs(off[i] - np.median(off[start:i])) > 120:
            segs.append((start, i))
            start = i
    segs.append((start, len(off)))
    out = []
    for a, b in segs:
        out.append(dict(off=float(np.median(off[a:b])), lo=r.logger.iloc[a], hi=r.logger.iloc[b - 1], n=b - a))
    return out


def build_timeline(sid, raw, gps, interval, flags):
    """Return a clean frame indexed by true UTC, plus flags for duplicates / clock / gaps."""
    raw = raw.copy()
    raw["ts"] = pd.to_datetime(raw["timestamp_utc"], errors="coerce")
    bad_ts = raw.ts.isna().sum()
    raw = raw.dropna(subset=["ts"]).reset_index(drop=True)
    if bad_ts:
        flags.add(sid, "all", raw.ts.min(), raw.ts.max(), "unreadable timestamps", "exclude",
                  f"{bad_ts} rows have timestamps that cannot be read and were dropped.")

    # 1. exact duplicate rows (same time, same values) -> re-sent data
    dup = raw.duplicated(subset=["timestamp_utc"] + CHANNELS, keep="first")
    if dup.any():
        d = raw[dup]
        flags.add(sid, "all", d.ts.min(), d.ts.max(), "duplicated rows (re-sent data)", "correct",
                  f"{dup.sum()} rows appear twice with identical values (appended out of order); "
                  f"drop the second copy, otherwise rain and sunshine totals are double-counted.")
        raw = raw[~dup].reset_index(drop=True)

    # 2. clock: compare logger time with GPS time
    segs = gps_clock_segments(gps) if not gps.empty else []
    raw["off"] = 0.0
    if segs and any(abs(s["off"]) >= CLOCK_MIN_OFFSET_MIN * 60 for s in segs):
        # Cut the data file (in file order) wherever the step is not one interval: a clock that jumps
        # back or forward shows up as one of these breaks. Each piece takes the clock offset that most
        # GPS sentences logged inside its time range agree on.
        r = gps[gps.ok & (gps.typ == "RMC") & (gps.status == "A")].dropna(subset=["gps", "logger"])
        g_t = r.logger.values
        g_off = np.round((r.logger - r.gps).dt.total_seconds().values / 60) * 60
        brk = np.where(raw.ts.diff() != pd.Timedelta(minutes=interval))[0]
        pieces = np.split(np.arange(len(raw)), brk[brk > 0])
        prev = 0.0
        for rows in pieces:
            lo, hi = raw.ts.iloc[rows[0]], raw.ts.iloc[rows[-1]]
            inside = g_off[(g_t >= np.datetime64(lo)) & (g_t <= np.datetime64(hi))]
            if len(inside):
                vals, cnt = np.unique(inside, return_counts=True)
                prev = float(vals[np.argmax(cnt)])
            raw.loc[rows, "off"] = prev
        for off in sorted(raw.off.unique()):
            if abs(off) < CLOCK_MIN_OFFSET_MIN * 60:
                continue
            rows = raw[raw.off == off]
            s = dict(off=off, n=int((g_off == off).sum()))
            shift_min = round(-s["off"] / 60)
            shift_rounded = round(-s["off"] / 60 / interval) * interval
            h = shift_rounded / 60
            flags.add(sid, "all", rows.ts.min() + pd.Timedelta(minutes=shift_rounded),
                      rows.ts.max() + pd.Timedelta(minutes=shift_rounded),
                      "logger clock wrong", "correct",
                      f"{s['n']} GPS sentences show the logger clock {abs(shift_min)} min "
                      f"{'behind' if shift_min > 0 else 'ahead of'} UTC (rows stamped {rows.ts.min():%Y-%m-%d %H:%M} to "
                      f"{rows.ts.max():%Y-%m-%d %H:%M}); add {h:+g} h to those timestamps.")
        raw["ts"] = raw.ts - pd.to_timedelta(
            (np.round(raw.off / 60 / interval) * interval).where(raw.off.abs() >= CLOCK_MIN_OFFSET_MIN * 60, 0),
            unit="min")
    elif segs:
        worst = max(segs, key=lambda s: abs(s["off"]))
        if abs(worst["off"]) >= 120:
            flags.add(sid, "all", worst["lo"], worst["hi"], "small clock drift", "keep",
                      f"Logger clock differs from GPS by {worst['off']/60:.0f} min; less than one interval, left as is.")

    # 3. remaining duplicate timestamps with different values -> cannot tell which is right
    dts = raw.ts.duplicated(keep=False)
    if dts.any():
        d = raw[dts]
        flags.add(sid, "all", d.ts.min(), d.ts.max(), "conflicting duplicate timestamps", "exclude",
                  f"{dts.sum()} rows share timestamps but have different values; which copy is right is unknown.")
        raw = raw[~dts]

    df = raw.set_index("ts").sort_index()[CHANNELS].apply(pd.to_numeric, errors="coerce")

    # 4. gaps
    full = pd.date_range(df.index.min().floor(f"{interval}min"), df.index.max(), freq=f"{interval}min")
    missing = pd.Series(~full.isin(df.index), index=full)
    for a, b, n in runs(missing, step=pd.Timedelta(minutes=interval)):
        if n >= 2:
            flags.add(sid, "all", a, b, "no data received", "exclude",
                      f"{n} records ({n*interval/60:.1f} h) missing; daily totals for these days are incomplete.")
    return df.reindex(full)


# ================================================================ per-station: single-series checks
def local_checks(sid, df, flags, mask):
    """Range, sentinel, spike and stuck-value checks. Updates mask (True = bad)."""
    step = df.index[1] - df.index[0]
    per_h = int(pd.Timedelta("1h") / step)

    # temperature
    t = df.temp_c
    med = t.rolling(2 * per_h + 1, center=True, min_periods=3).median()
    spike = (t.isin(SENTINELS) & ((t - med).abs() > SPIKE_TEMP_C)) | ((t - med).abs() > 2 * SPIKE_TEMP_C) | (t < -60) | (t > 60)
    for a, b, n in runs(spike.fillna(False)):
        flags.add(sid, "temp_c", a, b, "impossible temperature spike", "exclude",
                  f"Value {t[a]:.1f} °C against {med[a]:.1f} °C either side; {('a known sensor error code' if t[a] in SENTINELS else 'a one-off jump')}.")
        mask.loc[a:b, "temp_c"] = True

    # pressure
    p = df.pressure_hpa
    pm = p.rolling(2 * per_h + 1, center=True, min_periods=3).median()
    ps = ((p - pm).abs() > SPIKE_PRESS_HPA) | (p < 400) | (p > 1100)
    for a, b, n in runs(ps.fillna(False)):
        flags.add(sid, "pressure_hpa", a, b, "pressure spike", "exclude", f"{p[a]:.1f} hPa against {pm[a]:.1f} hPa either side.")
        mask.loc[a:b, "pressure_hpa"] = True

    # stuck values
    for ch, hours in STUCK_HOURS.items():
        for a, b, v, n in same_value_runs(df[ch], hours * per_h):
            if ch == "ghi_wm2" and v <= 5:      # dark at night is normal
                continue
            if ch == "rh_pct" and v >= 99:       # handled by the saturation check
                continue
            flags.add(sid, ch, a, b, "sensor stuck on one value", "exclude",
                      f"Reads exactly {v:g} for {n} records ({n/per_h:.0f} h) while the sun and the other channels change.")
            mask.loc[a:b, ch] = True

    # humidity: physically impossible values and long saturation
    rh = df.rh_pct
    sat = (rh >= 99).fillna(False)
    for a, b, n in runs(sat):
        if n / per_h > SATURATED_RH_HOURS:
            over = (rh[a:b] > 100).sum()
            flags.add(sid, "rh_pct", a, b, "humidity sensor saturated", "exclude",
                      f"RH at or above 99 % for {n/per_h:.0f} h without a break"
                      + (f", {over} readings above 100 % (impossible)" if over else "")
                      + "; real fog or rain does not last this long here.")
            mask.loc[a:b, "rh_pct"] = True
    lone = (rh > 100.5) & ~mask.rh_pct
    for a, b, n in runs(lone.fillna(False), max_gap=pd.Timedelta("1h")):
        flags.add(sid, "rh_pct", a, b, "humidity above 100 %", "exclude", f"{n} readings above 100 %, which is physically impossible.")
        mask.loc[a:b, "rh_pct"] = True
    bad = (rh < 0)
    for a, b, n in runs(bad.fillna(False)):
        flags.add(sid, "rh_pct", a, b, "negative humidity", "exclude", "RH below 0 % is impossible.")
        mask.loc[a:b, "rh_pct"] = True

    # other ranges
    for ch, lo, hi in [("wind_kmh", 0, 250), ("wind_dir_deg", 0, 360), ("rain_mm", 0, 50), ("ghi_wm2", -10, 1500)]:
        bad = ((df[ch] < lo) | (df[ch] > hi)).fillna(False)
        for a, b, n in runs(bad, max_gap=pd.Timedelta("1h")):
            flags.add(sid, ch, a, b, "value out of physical range", "exclude", f"{n} values outside {lo}..{hi}.")
            mask.loc[a:b, ch] = True


# ================================================================ cross-station checks
def reference(wide, sid, minimum=3):
    others = wide.drop(columns=[sid])
    ok = others.notna().sum(axis=1) >= minimum
    return others.median(axis=1).where(ok)


def neighbour_checks(st, data, mask, flags, latlon, record=True, only=None):
    """Compare each station with the median of the others. Returns dict of corrections."""
    corrections = {}
    sids = list(data)
    if len(sids) < 4:
        return corrections
    idx = data[sids[0]].index
    for s in sids[1:]:
        idx = idx.union(data[s].index)
    W = {ch: pd.DataFrame({s: data[s][ch].where(~mask[s][ch]) for s in sids}).reindex(idx) for ch in CHANNELS}
    elev = st.elevation_m

    for sid in (sids if only is None else [only]):
        lat, lon = latlon[sid]
        sday = lambda ix: solar_day(ix, lon)

        # ---- pressure: reduce the others to this station's height (hypsometric) ----
        T = W["temp_c"].add(273.15)
        T = T.apply(lambda c: c.fillna(T.median(axis=1))).ffill().bfill()
        p_s = W["pressure_hpa"][sid]
        est = {}
        for o in sids:
            if o == sid:
                continue
            tv = (T[o] + T[sid]) / 2
            est[o] = W["pressure_hpa"][o] * np.exp((elev[o] - elev[sid]) * 9.80665 / (287.05 * tv))
        pref = pd.DataFrame(est).median(axis=1)
        res = (p_s - pref).resample("1h").median().dropna()
        if len(res) > 96:
            segs = segments(res, 48, PRESS_SHIFT_HPA, 10, depth=2)
            base = segs[0][2]
            for a, b, m in segs[1:]:
                shift = m - base
                if abs(shift) < PRESS_SHIFT_HPA:
                    continue
                # refine to 10-minute resolution around the change
                r10 = (p_s - pref)[a - pd.Timedelta("3h"): a + pd.Timedelta("3h")].dropna()
                start = a
                if len(r10) > 6:
                    k = best_split(r10.values, 2)
                    if k:
                        start = r10.index[k[0]]
                end = b + pd.Timedelta("50min")
                post_sd = (p_s - pref)[start:end].std()
                corrections.setdefault(sid, []).append(("pressure_hpa", start, end, "add", -shift))
                if record:
                    flags.add(sid, "pressure_hpa", start, end, "pressure sensor offset", "correct",
                              f"Against the other stations (reduced to this height) pressure jumps by {shift:+.1f} hPa at "
                              f"{start:%d %b %H:%M} and stays steady (spread {post_sd:.1f} hPa); subtract {shift:.1f} hPa.")

        # ---- wind: ratio to neighbours, daily ----
        w_s = W["wind_kmh"][sid]
        wref = reference(W["wind_kmh"], sid)
        both = w_s.notna() & wref.notna()
        if both.sum() > 500:
            ds = full_days(w_s.where(both), lon, "sum")
            dr = full_days(wref.where(both), lon, "sum")
            lr = np.log((ds + 1) / (dr + 1))
            segs = segments(lr, 4, math.log(WIND_RATIO), 5, depth=2)
            base = segs[0][2]
            for a, b, m in segs[1:]:
                shift = m - base
                if abs(shift) < math.log(WIND_RATIO):
                    continue
                factor = math.exp(-shift)          # multiply logged values by this
                win = slice(solar_day_start(a, lon) - pd.Timedelta("36h"), solar_day_start(a, lon) + pd.Timedelta("60h"))
                start = solar_day_start(a, lon)
                k = ratio_split(w_s[win], wref[win])
                if k is not None:
                    start = k
                end = solar_day_start(b, lon) + pd.Timedelta("1D") - pd.Timedelta("10min")
                if b == lr.index[-1]:
                    end = idx.max()
                known = [f for f in UNIT_FACTORS if abs(factor / f - 1) < 0.12]
                if known:
                    f = known[0]
                    corrections.setdefault(sid, []).append(("wind_kmh", start, end, "mul", f))
                    if record:
                        flags.add(sid, "wind_kmh", start, end, "wind in wrong units", "correct",
                                  f"From {start:%d %b %H:%M} wind is {1/factor:.2f}x the neighbours' (was {math.exp(base):.2f}x before); "
                                  f"ratio {factor:.2f} matches {UNIT_FACTORS[f]}, so multiply by {f:.3g}.")
                else:
                    corrections.setdefault(sid, []).append(("wind_kmh", start, end, "mask", None))
                    if record:
                        flags.add(sid, "wind_kmh", start, end, "wind speed scale changed", "exclude",
                                  f"Wind changes from {math.exp(base):.2f}x to {math.exp(m):.2f}x the neighbours' with no known unit factor.")

        # ---- frozen anemometer: zero wind while neighbours blow ----
        per_h = 6
        zero = (data[sid].wind_kmh == 0)
        for a, b, n in runs(zero.fillna(False)):
            if n >= WIND_ZERO_HOURS * per_h and wref[a:b].mean() > 8:
                corrections.setdefault(sid, []).append(("wind_kmh", a, b, "mask", None))
                if record:
                    flags.add(sid, "wind_kmh", a, b, "anemometer not turning", "exclude",
                              f"Wind exactly 0 for {n/per_h:.0f} h while the other stations average {wref[a:b].mean():.0f} km/h (icing?).")

        # ---- temperature: lapse-adjusted residual; look for a change that only shows in sunshine ----
        tadj = W["temp_c"].add((elev - 1600) * LAPSE, axis=1)
        tres = tadj[sid] - reference(tadj, sid)
        cz = solar_cosz(idx, lat, lon)
        sunny = cz > 0.5
        dark = cz < -0.2
        d_day = tres[sunny].groupby(sday(tres[sunny].index)).mean()
        d_night = tres[dark].groupby(sday(tres[dark].index)).mean()
        rad = (d_day - d_night).dropna()
        if len(rad) > 10:
            segs = segments(rad, 4, TEMP_SHIFT_C, 4, depth=2)
            base = segs[0][2]
            bad = [(a, b, m) for a, b, m in segs[1:] if m - base > TEMP_SHIFT_C]
            if bad:
                a, b = bad[0][0], bad[-1][1]
                start = solar_day_start(a, lon)
                end = solar_day_start(b, lon) + pd.Timedelta("1D") - pd.Timedelta("10min")
                if b == rad.index[-1]:
                    end = idx.max()
                early = rad[a:].iloc[:5].mean() - base
                late = rad[:b].iloc[-5:].mean() - base
                corrections.setdefault(sid, []).append(("temp_c", start, end, "mask", None))
                if record:
                    flags.add(sid, "temp_c", start, end, "sun is heating the sensor", "exclude",
                              f"Runs warmer than its neighbours only in sunshine, clear from {start:%d %b} "
                              f"({early:+.1f} °C at first, {late:+.1f} °C by the end; nights unchanged), "
                              f"so daytime and Tmax are biased; not a fixed offset, so not correctable.")
        # plain offset change (e.g. a replaced sensor), all hours
        dall = full_days(tres, lon)
        if len(dall) > 10:
            segs = segments(dall, 4, 1.5, 6, depth=1)
            if len(segs) > 1 and abs(segs[1][2] - segs[0][2]) > 1.5:
                a, b, m = segs[1]
                end_off = idx.max() if b == dall.index[-1] else solar_day_start(b, lon) + pd.Timedelta("1D") - pd.Timedelta("10min")
                already = any(r["station_id"] == sid and r["channel"] == "temp_c" and r["issue"].startswith("sun") for r in flags.rows)
                corrections.setdefault(sid, []).append(("temp_c", solar_day_start(a, lon), end_off, "mask", None))
                if not already and record:
                    flags.add(sid, "temp_c", solar_day_start(a, lon), end_off,
                              "temperature offset changed", "exclude",
                              f"Day and night alike shift by {m - segs[0][2]:+.1f} °C against neighbours from {a:%d %b}.")

        # ---- rain: missed rain days and single dumps ----
        r_s = W["rain_mm"][sid]
        rref_day = pd.DataFrame({o: W["rain_mm"][o].groupby(sday(idx)).sum(min_count=100) for o in sids if o != sid})
        mine = r_s.groupby(sday(idx)).sum(min_count=100)
        wet = (rref_day >= 1).sum(axis=1) >= max(2, int(0.6 * rref_day.shape[1]))
        missed = (rref_day.median(axis=1) >= RAIN_REF_MM) & wet & (mine == 0)
        rref10 = reference(W["rain_mm"], sid)
        dumps = r_s[(r_s >= RAIN_DUMP_MM)]
        dumps = dumps[(rref10.reindex(dumps.index).fillna(0) < 0.5)]
        md = list(missed[missed].index)
        used_dumps = set()
        if md:
            # group missed days that are not separated by a day where this station did record rain
            groups, cur = [], [md[0]]
            for d in md[1:]:
                between = mine[cur[-1] + pd.Timedelta("1D"): d - pd.Timedelta("1D")]
                if (between > 0).any():
                    groups.append(cur)
                    cur = [d]
                else:
                    cur.append(d)
            groups.append(cur)
            for g in groups:
                start = solar_day_start(g[0], lon)
                end = solar_day_start(g[-1], lon) + pd.Timedelta("1D") - pd.Timedelta("10min")
                lost = rref_day.median(axis=1)[g].sum()
                after = dumps[(dumps.index > start) & (dumps.index <= end + pd.Timedelta("7D"))]
                txt = (f"Records 0 mm on {len(g)} day(s) when the other stations' median was {lost:.0f} mm in total")
                if len(after):
                    dump_end = after.index.max() + pd.Timedelta("20min")
                    dump_tot = r_s[after.index.min() - pd.Timedelta("10min"): dump_end].sum()
                    end = max(end, dump_end)
                    used_dumps.update(after.index)
                    txt += (f", then {dump_tot:.1f} mm in a few minutes at {after.index.min():%d %b %H:%M} with no rain anywhere else: "
                            f"a blocked funnel being cleared. Total looks about right but the timing is lost.")
                elif len(g) == 1:
                    if record:
                        flags.add(sid, "rain_mm", start, end, "missed one rain day", "keep",
                                  txt + "; a single day with no dump afterwards and the gauge working the next day "
                                  "looks like a storm that missed this site, not a fault.")
                    continue
                else:
                    txt += "; the gauge looks blocked."
                corrections.setdefault(sid, []).append(("rain_mm", start, end, "mask", None))
                if record:
                    flags.add(sid, "rain_mm", start, end, "rain gauge blocked", "exclude", txt)
        for t in dumps.index:
            if t in used_dumps:
                continue
            corrections.setdefault(sid, []).append(("rain_mm", t, t, "mask", None))
            if record:
                flags.add(sid, "rain_mm", t, t, "rain dump", "exclude",
                          f"{r_s[t]:.1f} mm in 10 minutes while no other station had rain.")

        # ---- sunshine: timing against the sun's position ----
        g = W["ghi_wm2"][sid].dropna()
        if len(g) > 1000:
            czs = solar_cosz(g.index, lat, lon).clip(lower=0)
            for wk, gw in g.groupby(pd.Grouper(freq="7D")):
                if len(gw) < 300 or gw.sum() == 0:
                    continue
                c = czs.loc[gw.index]
                lags = range(-36, 37)
                corr = [np.corrcoef(gw.values, c.shift(k).fillna(0).values)[0, 1] for k in lags]
                best = list(lags)[int(np.nanargmax(corr))] * 10
                if abs(best) >= 40 and record:
                    flags.add(sid, "ghi_wm2", gw.index.min(), gw.index.max(), "sunshine out of step with the sun", "exclude",
                              f"Daily sunshine curve peaks {best:+d} min from solar noon for this position; clock or position wrong.")
    return corrections


def apply_corrections(data, mask, corrections):
    out = {s: d.copy() for s, d in data.items()}
    m2 = {s: m.copy() for s, m in mask.items()}
    for sid, items in corrections.items():
        for ch, a, b, kind, val in items:
            if kind == "add":
                out[sid].loc[a:b, ch] += val
            elif kind == "mul":
                out[sid].loc[a:b, ch] *= val
            else:
                m2[sid].loc[a:b, ch] = True
    return out, m2


# ================================================================ keep flags (odd but real)
def keep_checks(st, data, mask, flags):
    zmed = st.elevation_m.median()
    sids = list(data)
    for sid in sids:
        d = data[sid]
        t0, t1 = d.index.min(), d.index.max()
        dz = st.elevation_m[sid] - zmed
        if abs(dz) > 700:
            flags.add(sid, "all", t0, t1, "far colder, lower pressure than others", "keep",
                      f"Station is {dz:+.0f} m from the network median height; its low pressure, cold and humid air "
                      f"are what that height should give, not faults. Don't average it with the plains stations.")
        # short saturation episodes during rain or at night -> real fog / cloud
        had_fault = any(r["station_id"] == sid and r["channel"] == "rh_pct" and r["action"] == "exclude" for r in flags.rows)
        if not had_fault:
            continue
        rh = d.rh_pct.where(~mask[sid].rh_pct)
        sat = (rh >= 99).fillna(False)
        eps = [(a, b, n) for a, b, n in runs(sat, max_gap=pd.Timedelta("1h")) if n >= 6]
        for a, b, n in eps:
            others_wet = sum(1 for o in sids if o != sid and (data[o].rain_mm[a - pd.Timedelta("6h"): b + pd.Timedelta("6h")].sum() > 0.5))
            own_rain = d.rain_mm[a - pd.Timedelta("6h"): b + pd.Timedelta("6h")].sum()
            if own_rain > 0 or others_wet >= 2:
                flags.add(sid, "rh_pct", a, b, "humidity 100 % (fog/rain)", "keep",
                          f"{n/6:.0f} h at 100 % with rain here ({own_rain:.1f} mm) "
                          f"or at {others_wet} other stations, then dropping back: real fog/rain, unlike this sensor's stuck spell.")


# ================================================================ maintenance log notes
SNAP_ISSUES = {"sun is heating the sensor"}


def attach_maintenance(flags, notes, latlon):
    """Add the volunteer's own words to a flag when a note for that station falls at its start or end.
    For slow-onset changes found by change-point (daily resolution), a note up to 7 days *before* the
    detected start is taken as the likely cause and the flag is moved back to that day (conservative)."""
    for r in flags.rows:
        s = pd.Timestamp(r["start_utc"])
        e = pd.Timestamp(r["end_utc"])
        if r["channel"] == "metadata" or s == e or r["action"] == "keep":
            continue
        best = None
        for d, sid, txt in notes:
            if sid != r["station_id"]:
                continue
            near = min(abs((d - s.normalize()).days), abs((d - e.normalize()).days))
            if near <= 1:
                best = (d, txt, False)
                break
            if r["issue"] in SNAP_ISSUES and pd.Timedelta(0) < s - d <= pd.Timedelta("7D"):
                best = (d, txt, True)
        if not best:
            continue
        d, txt, snap = best
        short = txt if len(txt) < 80 else txt[:77] + "..."
        if snap:
            lon = latlon.get(r["station_id"], (0, 0))[1]
            r["note"] += (f" It is a ramp that starts small; log {d:%d %b} (\"{short}\") "
                          f"is the likely start, so excluded from then.")
            r["start_utc"] = solar_day_start(d, lon).strftime(FMT)
        else:
            r["note"] += f" Log {d:%d %b}: \"{short}\""


def clip_to_data(flags, data):
    for r in flags.rows:
        d = data.get(r["station_id"])
        if d is None or d.empty:
            continue
        s, e = pd.Timestamp(r["start_utc"]), pd.Timestamp(r["end_utc"])
        r["start_utc"] = max(s, d.index.min()).strftime(FMT)
        r["end_utc"] = min(e, d.index.max()).strftime(FMT)


# ================================================================ main
def main():
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    pack = Path(sys.argv[1])
    st = load_stations(pack)
    notes = load_maintenance(pack)
    flags = Flags()
    data, mask, latlon = {}, {}, {}
    for sid, row in st.iterrows():
        f = pack / "data" / f"{sid}.csv"
        if not f.exists():
            flags.add(sid, "all", "1970-01-01 00:00", "1970-01-01 00:00", "no data file", "exclude", f"{f.name} is missing from the pack.")
            continue
        raw = pd.read_csv(f)
        gps = load_gps(pack / "gps" / f"{sid}.nmea")
        interval = int(row.get("logger_interval_min", 10) or 10)
        df = build_timeline(sid, raw, gps, interval, flags)
        latlon[sid] = check_gps_metadata(sid, row, gps, flags, df.index.min(), df.index.max())
        m = pd.DataFrame(False, index=df.index, columns=CHANNELS)
        local_checks(sid, df, flags, m)
        data[sid], mask[sid] = df, m

    # neighbour checks twice: first pass to find big faults, second with them removed from the references
    corr = neighbour_checks(st, data, mask, flags, latlon, record=False)
    d2, m2 = apply_corrections(data, mask, corr)
    clean_data = {}
    for sid in data:   # each station judged on its own raw values, references use cleaned neighbours
        clean_data[sid] = d2[sid]
    corr_final = {}
    for sid in data:
        tmp_d = dict(clean_data)
        tmp_m = dict(m2)
        tmp_d[sid], tmp_m[sid] = data[sid], mask[sid]
        sub_flags = Flags()
        c = neighbour_checks(st, {sid: tmp_d[sid], **{o: tmp_d[o] for o in data if o != sid}},
                             {sid: tmp_m[sid], **{o: tmp_m[o] for o in data if o != sid}},
                             sub_flags, latlon, record=True, only=sid)
        flags.rows += [r for r in sub_flags.rows if r["station_id"] == sid]
        if sid in c:
            corr_final[sid] = c[sid]
    d3, m3 = apply_corrections(data, mask, corr_final)
    keep_checks(st, d3, m3, flags)
    attach_maintenance(flags, notes, latlon)
    clip_to_data(flags, data)

    out = pd.DataFrame(flags.rows, columns=["station_id", "channel", "start_utc", "end_utc", "issue", "action", "note"])
    out = out.drop_duplicates().sort_values(["station_id", "start_utc", "channel"])
    out.to_csv("flags.csv", index=False)
    print(f"wrote flags.csv: {len(out)} flags ({(out.action=='exclude').sum()} exclude, "
          f"{(out.action=='correct').sum()} correct, {(out.action=='keep').sum()} keep)")


if __name__ == "__main__":
    main()
