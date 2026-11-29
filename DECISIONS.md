# DECISIONS.md

## 01 Which station to visit first: S04 (Foothills Community Garden)
If we can only visit one site right now, it has to be **S04**. After elevation adjustment, S04 runs warmer than its neighbours on sunny middays—by about +0.5 °C before 15 March, climbing to roughly +5 °C by 11 April—while nighttime differences stay flat around +0.5 °C. Stronger sunlight makes the gap worse (+3.8 °C when GHI exceeds 800 W/m², versus +0.6 °C at night). Unlike the other issues, this bias is actively getting worse, can't be fixed remotely, and still looks believable enough to slip past anyone checking the website. Since temperature drives the climate summary, S04 comes first.

On site, I'd inspect the radiation shield first: check if paint got onto the plates or between the gaps when the post was repainted on 15 March, whether the shield was remounted closer to the fence, or if spring plant growth is blocking airflow (since the bias keeps rising, paint alone probably doesn't explain all of it). Before touching anything, take a shaded reference thermometer reading, clean or unblock the shield and shift it away from the fence if needed, take a second reading, and snap a timestamped photo.

**Why not the others?**
* **S03 (runner-up):** Froze at 6.5 °C for 80 hours (18–21 March) with four −40 / 85 °C spikes (85 °C is the power-up default for DS18B20-style sensors). Likely a loose cable, which is easy to filter out automatically, and the remaining data is clean.
* **S07, S02, S06, S08:** None need an urgent site trip—S07 is a ×3.6 unit fix, S02 needs a −6.8 hPa offset until recalibration, S06's clock syncs via GPS, and S08 is a SIM issue.

## 02 Least certain call: S04 temperature exclusion start (15 Mar vs. 21 Mar)
The hardest judgment call is whether to exclude S04 temperature data from **15 March** or **21 March**.

* **For 15 March:** The post was repainted that day, and radiation bias ramps up gradually, so starting on the 15th is the safer bet.
* **For 21 March:** Change-point detection only clearly flags a break on 21 March, while 15–20 March daily differences (+0.4, −0.6, −0.4, +0.7, −0.2 °C) sit inside normal day-to-day noise. Excluding from the 15th risks dropping six valid days.

Reference choice also shifts the result—with a different reference group in the test pack, the break moved to 30 March. What settles this is a shaded reference reading beside the shield on a sunny afternoon, or a photo/timestamp from the volunteer showing whether the shield itself got painted. *(S06's single dry day on 6 March was kept, though it's hard to tell for sure if a storm missed it or the bucket momentarily stuck.)*

## 03 Where the AI got things wrong
* **Solar-noon timing:** Grouping by UTC day to find the "sunshine midpoint" made every station look ~30 minutes early—even ones with valid GPS clocks—because Colorado afternoons cross 00:00 UTC. Lag correlation against actual sun position fixed it (all within ±20 minutes).
* **Test-pack pressure break:** A planted −3 hPa drop on 20 March was flagged on 18 March because `fillna(Series, axis=0)` left `NaN`s during S03's stuck-temperature gap, pulling the detector to the missing data.
* **Maintenance-log backtracking:** Shifting change-points back to any log note within 7 days wrongly moved S06's planted offset to a 24 March battery swap, so that rule is now restricted to sun-heating checks.
* **False rain-gauge block:** An early pass flagged S06's single rainless day as a blocked funnel, even though S06 ran warmer than neighbours that day—suggesting the storm missed it.

## 04 Scaling to 500 unattended stations next year
* **Change:** Compare each site against its **nearest 5–10 neighbours** (by distance and elevation) rather than the whole network, keep per-station history for self-comparison, combine flags into a priority score with a **ranked "top 10 to visit"** list, and auto-apply only safe fixes (duplicates, GPS clock sync, known unit factors).
* **Drop:** Main-output "keep" notes and raw log keyword matching (helpful for 8 stations, noise for 500), plus hard-coded thresholds in favour of per-station percentiles.
* **Never automate:** Silently altering values without human sign-off (pressure offsets, wind factors), flagging unusual microclimates or mountain sites as "broken" automatically, or dispatching techs without human review.

## 05 By-hand solar noon check at S04 (20 March 2025)
At **105.146° W** and 15° per hour, the UTC offset is `105.146 / 15 = 7.010 hours` (**7 h 00.6 min**), putting mean solar noon at `12:00 + 7:00.6 = 19:00.6 UTC`. Adding roughly **+7.5 minutes** for the 20 March equation of time (sun running slow) gives **~19:08 UTC** (12:08 MST / 13:08 MDT), matching the ~19:09 UTC check (~50° solar elevation).

**Why it helps:** GHI should peak near solar noon. A multi-hour shift (like S06 after 24 March, ~6 hours off) flags a bad clock, and solar noon also defines daytime hours for sun-heating checks.
