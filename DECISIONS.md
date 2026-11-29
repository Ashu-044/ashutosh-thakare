# DECISIONS.md

## 01. The visit – S04 Foothills Community Garden

I would choose S04 for the first site visit because its temperature readings seem to be getting further away from the surrounding stations over time. On sunny afternoons, it is around 0.5°C warmer than nearby stations before 15 March, but this increases to about 5°C by 11 April. At night, the difference stays close to 0.5°C. This suggests that the problem is related to sunlight rather than a general temperature issue.

The maintenance log shows that the post holding the shield was repainted on 15 March. I would first check whether paint has affected the shield, whether it has been moved closer to the fence, or whether plants have grown around it. I would then compare its reading with a reference thermometer in the shade, clean and unblock the shield, move it away from the fence if needed, and take another reading. I would also take a photo and record the time.

I would not choose S03 first, even though it has some obvious errors. Its temperature was stuck at 6.5°C for around 80 hours, and it also recorded four error values. These problems are easier to identify automatically, whereas S04 has believable readings that could easily go unnoticed. Since temperature is important for the climate summary, checking S04 is more urgent.

## 02. My least certain decision – When to exclude S04 data

The decision I am least sure about is whether the temperature data should be excluded from 15 March or 21 March.

There are reasons for both dates. The post was repainted on 15 March, so it is possible that the problem started that day and gradually became worse. On the other hand, the change-point test clearly identifies the change from 21 March. The readings between 15 and 20 March are quite close to normal daily variation, so removing all six days might mean throwing away useful data.

The result also changed when a different set of reference stations was used. In that test, the change was detected from 30 March. This makes me less confident about choosing an exact start date.

I would like to check a reference thermometer reading taken beside the shield on a sunny afternoon. A photo from the volunteer showing exactly when the painting happened and whether the shield itself was painted would also help me make a better decision.

## 03. Where the AI made mistakes

I noticed a few cases where the AI's first results looked reasonable but were actually wrong.

- **Solar-noon calculation:** The AI initially grouped sunshine readings by UTC date. This made the solar peak appear around 30 minutes early at every station. I noticed the problem because even stations with correctly set GPS clocks showed the same difference. The issue was that the afternoon in Colorado crossed midnight in UTC. After comparing the readings with the sun's actual position, the results were within about 20 minutes.

- **Pressure readings:** The AI detected a pressure change on 18 March, even though the planted fault started on 20 March. This happened because a pandas operation left some missing values during S03's stuck-temperature period. The result was misleading, and I only caught it because I already knew the actual date of the planted fault.

- **Maintenance log:** The AI used a rule that moved the start of a problem back to a maintenance note within seven days. This incorrectly linked S06's offset to its battery replacement on 24 March. I decided that this rule should only be used for the sunshine-related check.

- **Rain gauge:** The first version also described S06's single dry day as a blocked rain gauge. However, S06 was warmer than the other stations that day, so it was possible that the storm simply missed the station. This was a good reminder not to assume that every unusual reading means the equipment is faulty.

## 04. What I would change for next year

If the system is expanded to 500 stations, I would make a few changes. Instead of comparing every station with all the others, I would compare each one with its nearest 5–10 stations, taking distance and height into account. I would also keep a history for each station so that changes can be compared with its own past readings.

I would replace the separate warning flags with a score for each station and produce a ranked list of the ten stations that need a visit. Simple and reliable corrections, such as duplicate removal, GPS clock corrections and known unit conversions, could be automated.

However, I would not allow the system to silently correct pressure offsets or wind factors. A person should check and approve those changes first. I also would not want the system to decide automatically that an unusual reading is wrong, especially for stations in places like mountains where unusual conditions may be perfectly normal. The system should help identify problems, but the final decisions should remain with a person.

## 05. Solar noon at S04 on 20 March 2025

S04 is located at 105.146° W. Since the Earth rotates 15 degrees per hour, I divided 105.146 by 15. This gives approximately 7 hours and 1 minute.

Adding this to 12:00 gives a mean solar noon of about 19:00.6 UTC. After allowing for the equation of time, which is approximately 7.5 minutes on 20 March, the final solar noon is around **19:08 UTC**.

This is useful because the sunshine reading (GHI) should normally reach its peak close to solar noon. If a station shows its peak several hours away from this time, it may have a clock problem. It also helps identify the daytime period when checking whether sunlight is affecting temperature readings.
