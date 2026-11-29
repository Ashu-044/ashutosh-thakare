# DECISIONS.md

## 01 Which station to visit first: S04 (Foothills Community Garden)
If we can only send someone to one site, it has to be **S04**. After adjusting for elevation, S04 runs warmer than its neighbours on sunny middays—by about +0.5 °C before 15 March, climbing to roughly +5 °C by 11 April—while nights stay unchanged at around +0.5 °C. The hotter the sun gets, the worse the gap (+3.8 °C when GHI is above 800 W/m², compared to +0.6 °C at night). Unlike the other issues, this bias is actively getting worse, can't be patched from the desk, and still looks plausible enough that nobody catching a glimpse of the website would flag it. Since temperature drives the climate summary, S04 takes priority.

On site, I'd check the radiation shield first—specifically whether paint got onto the plates or into the gaps when the post was repainted on 15 March, if the shield was remounted closer to the fence, or if spring growth is choking airflow around it (since the bias keeps climbing, paint alone probably doesn't explain all of it). Before touching anything, take a reference thermometer reading in the shade, clean or unblock the shield and shift it away from the fence if needed, take a second reading, and snap a photo with the timestamp.

**Why not the others?**
* **S03 (second choice):** Stuck at 6.5 °C for 80 hours (18–21 March) with four −40 / 85 °C spikes (85 °C is what DS18B20-type sensors spit out on power-up). Probably a loose cable, which is annoying, but those errors are easy to filter out automatically and the rest of the series is clean.
* **S07, S02, S06, S08:** None of these justify a truck roll right now—S07 is just a ×3.6 unit fix, S02 needs a −6.8 hPa offset until recalibration, S06's clock can be synced via GPS, and S08 is a SIM issue.

## 02 Least certain call: when S04's temperature exclusion starts (15 Mar vs. 21 Mar)
The hardest call is whether to cut S04's temperature record starting **15 March** or **21 March**.

* **Why 15 March:** That's the day the post was repainted, and a radiation bias usually starts small and ramps up, so cutting from the 15th is the safe play.
* **Why 21 March:** The change-point test doesn't clearly pick up a shift until 21 March, and the daily differences from 15–20 March (+0.4, −0.6, −0.4, +0.7, −0.2 °C) look like normal day-to-day noise. Cutting from the 15th risks throwing out six good days.

It also depends on which stations you compare against—in the test pack with a different reference group, the break didn't show up until 30 March. What would actually settle it is a side-by-side reference reading next to the shield on a sunny afternoon, or hearing from the volunteer what time they painted and whether paint got on the shield itself. *(Aside from that, S06's single dry day on 6 March was kept—it's hard to be 100% sure whether a storm missed it or the bucket stuck for a day.)*

## 03 Where the AI got things wrong
* **Solar-noon timing:** Grouping data by UTC day to find the "sunshine midpoint" made every station look ~30 minutes early, even ones with valid GPS clocks. Because afternoon in Colorado crosses 00:00 UTC, UTC-day grouping chopped the afternoon off. Switching to lag correlation against actual sun position fixed it, putting every station within ±20 minutes.
* **Pressure change-point in the test pack:** A planted −3 hPa drop on 20 March was flagged on 18 March instead. `fillna(Series, axis=0)` in pandas quietly left `NaN`s in place during S03's stuck-temperature gap, and the detector snapped to the missing data. Only caught it because we knew when the fault was injected.
* **Maintenance-log backtracking:** Pushing change-points back to any maintenance note within 7 days wrongly dragged S06's planted offset back to a 24 March battery swap, so that rule is now limited to sun-heating checks.
* **False rain-gauge block:** An early draft flagged S06's single rainless day as a blocked funnel, even though S06 ran warmer than nearby sites that day—meaning the storm likely just missed it.

## 04 Scaling to 500 unattended stations next year
* **Change:** Benchmark each site against its **nearest 5–10 neighbours** (by distance and elevation) instead of the whole network, store per-station history so sites get checked against their own baseline too, roll flags into a priority score with a **ranked "top 10 to visit"** list, and only auto-apply safe fixes (deduplication, GPS clock sync, known unit conversions).
* **Drop:** "Keep" notes and raw maintenance-log keyword matching in the main output (manageable for 8 stations, pure clutter at 500), plus hard-coded thresholds in favour of per-station percentiles.
* **Never automate:** Silently altering values without human sign-off (pressure offsets, wind factors), declaring a weird microclimate or mountain station "broken" automatically, or dispatching field techs without a person reviewing the ranked list.

## 05 By-hand solar noon check at S04 (20 March 2025)
S04 sits at **105.146° W**. Since the sun moves 15° per hour, `105.146 / 15 = 7.010 hours` (**7 h 00.6 min**), putting mean solar noon at `12:00 + 7:00.6 = 19:00.6 UTC`. On 20 March the equation of time is roughly **−7.5 minutes** (the sun runs a bit slow in March), so adding ~7.5 minutes puts true solar noon around **19:08 UTC** (12:08 MST / 13:08 MDT)—matching the ~19:09 UTC check with the sun around 50° elevation.

**Why bother:** GHI should peak right around this window. If a station peaks hours away (like S06 after 24 March, roughly 6 hours off), its clock is bad. It also defines which hours count as daytime for the sun-heating check.
