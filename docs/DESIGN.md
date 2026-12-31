# HF Predictor: design plan

Date: 2026-12-31. Status: draft for review. Stages 0 to 3 are built.

The name "HF Predictor" is final (31 December 2026).

## 1. What this is and why

ACE-HF PRO was a Windows program that let hams and shortwave listeners see HF propagation: pick a path, see when each band opens, and watch coverage move across a world map. It can no longer be bought or downloaded from its maker. This project replaces that way of working on Windows and Linux.

It uses VOACAP, the same prediction engine ACE-HF used. It is a new program with its own name, code and look. It copies no ACE-HF code, artwork, text or data files.

### Goals for version 1

- Answer "when and on which band can I work or hear this place?" in a few seconds.
- Answer "where am I heard?" and "what can I hear?" as an animated world map.
- Compare up to 18 paths side by side, for a contest or a list of favourite stations.
- Work without an internet connection after installation.
- Install normally on Windows and Linux, with nothing else to set up.
- Show VOACAP's own numbers, unchanged.

### Not in version 1

- Live band conditions, spots, or a forecast for one particular day. NOAA's current space weather is shown beside the prediction but never changes it (section 4.5).
- Logging, rig control, or contest scoring.
- macOS, phones, or a web version.
- 160 m and 6 m. The engine's antenna range is 2 to 30 MHz.

### What would make it a failure even if it runs

- Numbers that differ from VOACAP with no explanation.
- An old result shown after an input was changed.
- A window that freezes while maps are calculated.
- Screens that look like a DOS program or cannot be resized. One ACE-HF review complained of exactly this.
- Showing a monthly median as if it were today's forecast.

## 2. What has already been tested

These tests used throwaway copies in a scratch folder. Nothing was installed.

| Question | Result |
| --- | --- |
| Is the engine free to use? | Yes. VOACAP is US government work, and the changes in the `voacapl` version are CC0. Two small helper programs in the package are GPL-3; this project will not use them. |
| Does it build for Windows? | Yes. It cross-compiled from this Linux PC into one 1.6 MB program that needs only standard Windows system files. It ran under Wine, and in stage 0 passed every engine test on GitHub's Windows machine. |
| Do Windows and Linux agree? | The reference circuit was identical in every value compared. A 31 x 31 map differed in 2 of 964 rows, in the last digit. Two Linux computers can differ as much; at the South Pole one value differed by 2 in the last digit. |
| Does it match the supplied reference output? | Yes, after a fix in stage 0: 2 of 628 rows differ, by at most 0.1. Before it, 94 rows differed by up to 2 units, because upstream voacapl never finds its magnetic pole file. The Debian package has the same fault. |
| How fast is one circuit? | About 0.01 s for the 24-hour reference circuit. |
| How fast are maps? | 24 hourly world maps, 61 x 61 points, one frequency: 6.6 s using 5 of 6 cores. Ten frequencies should take about a minute (estimated from that, not measured). |
| Does "what can I hear" work? | Yes. The engine has its own mode for it, tested on a 31 x 31 map. |
| Do dipoles, verticals and yagis work? | Yes, each of the supplied sample antennas ran. |

### Engine behaviour the program must handle

1. **Folder paths over 128 characters fail.** Running from inside a job folder with relative paths avoids this. That worked with a 165-character path containing an accented letter, natively and under Wine.
2. **Some errors make it wait for a key press.** A misspelled antenna file does this. The engine must run with keyboard input closed and a time limit.
3. **It can report success after failing.** In the missing-antenna test it returned the "success" code. Every result file must be checked before use.
4. **A failed run leaves an old result file in place.** Each run therefore gets a new, empty folder.
5. **Upstream voacapl has path faults.** It misses the magnetic pole file, and a map run can delete files beside the data folder. Our copy fixes both; see `engine/SOURCE.md`. Other voacapl programs will therefore differ slightly from this one.
6. **The Windows build accepts 9 map settings per run, Linux 25.** Both will use 9 or fewer.

## 3. Approaches considered

**A. Desktop app with the original VOACAP bundled (chosen).** Python and PySide6 for the screens; the Fortran engine runs as a separate program. The numbers stay VOACAP's own, an engine fault cannot crash the window, and several copies can run at once. The cost is building the engine for each system and handling the quirks above.

**B. Rust version of the engine (`hfcast`).** Its author reports output identical to VOACAP, and it would be simpler to package. It started in August 2026, has one main author, and leaves some required data files out of its published package. It is a possible replacement later, because the engine sits behind one small interface.

**C. Local program shown in a web browser.** Easy to build, and one existing project (SW Finder) does this for broadcasts. It feels less like the desktop tool being replaced.

**D. Python version of the engine (`dvoacap`).** Its own page reports 86.6% validation against VOACAP. That conflicts with the goal of showing VOACAP's numbers.

## 4. What the user sees

One resizable window. The left panel holds the inputs. The right side has three tabs. A Ham/SWL switch at the top changes defaults and wording; it does not change how predictions are made.

| | Ham mode | SWL mode |
| --- | --- | --- |
| Your station | Transmitter and receiver | Receiver |
| Other end | DXCC entity, city, grid square or coordinates | Broadcast transmitter site, city or coordinates |
| Frequencies | Ham bands, 80 m to 10 m | Broadcast bands or typed frequencies |
| Starting mode | CW, SSB, FT8 | AM broadcast |
| Map opens as | "Where am I heard?" | "What can I hear?" |

### 4.1 Circuit

```
 [Ham | SWL]   December 2026   Sunspots: 81 (57 used)  [Update]
+-------------+---------------------------------------------------+
| From        |  Circuit | Coverage map | Group chart             |
|  Home       |  SNR by hour and band               now: 14 UTC  |
| To          |  UTC  00 02 04 06 08 10 12 14 16 18 20 22         |
|  Japan      |  80m  ## ## ## ++ .  .  .  .  .  ++ ## ##         |
| Power 100 W |  40m  ## ## ## ## ++ .  .  .  ++ ## ## ##         |
| Antennas    |  20m  .  .  .  ++ ## ## ++ ++ .  .  .  .          |
| Mode  CW    |  10m  .  .  .  .  .  ++ .  .  .  .  .  .          |
| Noise       |  ## good   ++ marginal   .  closed                |
| Path short  |---------------------------------------------------|
|             |  Selected: 20m 14 UTC   SNR, reliability, MUF,    |
|             |  signal, takeoff angle      Best now: 20m         |
+-------------+---------------------------------------------------+
```

(The values are invented to show the layout.)

- The main chart shows signal-to-noise by hour and band. Buttons switch it to reliability, signal strength or takeoff angle.
- A second chart shows the MUF and the best band through the day, with a line at the current time.
- Selecting a cell shows its full numbers.
- "Good" and "marginal" compare the prediction with what the chosen mode needs. The rule is shown in the legend.

### 4.2 Coverage map

- World map with land, borders, your location, and the day/night line.
- Direction: "Where am I heard?" or "What can I hear?"
- Colour by signal-to-noise, reliability, signal strength or MUF, with a palette that colour-blind users can read.
- Play, pause, step and speed controls, animating by hour or by frequency.
- The current hour is calculated and shown first. Other hours fill in behind it, with a progress bar and Cancel.
- Hovering shows distance, bearing and values. Clicking a place makes it the other end of the Circuit tab.
- Two projections: flat world, and azimuthal centred on your station for beam headings.
- Export the current picture as PNG, or the animation as GIF.

### 4.3 Group chart

- A table of up to 18 named paths against bands for one hour, coloured in the same way as the Circuit chart.
- Each path can have its own antennas, power and frequencies.
- A path is a copy of what is on the left when "Add path" is pressed. The month and sunspots are shared by the whole group and stay those on the left. Opening a path puts it in the Circuit tab.
- It follows the clock by default. A slider looks ahead for planning, up to 23 hours. The hour chosen stays until it arrives, and then the chart follows the clock again.
- A path that fails says so in its row; the others are still shown.
- Groups can be saved, loaded and copied. There is no limit on the number of saved groups.

### 4.4 Settings

Station location, usual power and antennas, noise level, mode requirements, sunspot scaling, map detail, colours, and number of processor cores to use.

### 4.5 Space weather

A line across the top shows today's solar flux, A and K indices, and any radio blackout or geomagnetic storm, with the time NOAA issued them. During a storm or blackout, or when a stronger storm is expected, a second line says what NOAA states it does to HF, and that the chart does not include it.

- VOACAP predicts a typical day of a month. These numbers are never put into it.
- Nothing is fetched until asked. "Get from NOAA" fetches once. "Keep updated" fetches at start and every 15 minutes, and is off at first.
- Without internet the last numbers stay, with a message. Flux, A and K are marked "old" after 6 hours. Blackout and storm levels carry their own time and are old after 1 hour; their warnings then disappear.
- Sources: NOAA's 3-hourly bulletin `wwv.txt` and `noaa-scales.json`. The one-minute K file is not used: it showed false zeros on 31 December 2026.

## 5. How predictions are set up

### 5.1 Starting values

| Setting | Start value | Source |
| --- | --- | --- |
| Ionosphere data | CCIR | voacap.com advises CCIR and against URSI88 |
| Calculation method | 20, or 30 when the path is over 7000 km | voacap.com |
| Man-made noise | 145 residential, 155 quiet | voacap.com |
| Minimum takeoff angle | 3 degrees, or 1 for better antenna sites | voacap.com |
| Required reliability | 90% | voacap.com |
| Required SNR: CW | 24 dB-Hz | voacap.com |
| Required SNR: SSB | 45 dB-Hz | voacap.com |
| Required SNR: AM broadcast | 67 dB-Hz | voacap.com, "reasonable" listening |
| Required SNR: FT8 | 13 dB-Hz | VOACAP blog, 2018 |
| Required SNR: WSPR | 3 dB-Hz | VOACAP blog, 2018 |

All of these can be changed, and the values used are shown with every result.

### 5.2 Sunspot numbers

VOACAP needs a smoothed monthly sunspot number. The numbering changed in 2015, and the ionosphere data was built on the older scale. The sources disagree on what to do:

- ITU-R P.371-9 says to multiply today's numbers by 0.6 for these maps.
- The body that publishes the numbers (SILSO) reports a net rise of about 45% in recent decades, which works out at about 0.7.
- voacap.com points to the SILSO numbers and does not mention scaling.

**Call made here:** multiply by 0.7 by default, with 0.6 and "no scaling" as options. The screen always shows both numbers, such as "81 (57 used)".

Measured in stage 1 on six paths (900 to 12,000 km), 100 W CW with dipoles at 10 m, compared with 0.7:

| Month (predicted number) | 0.6: mean MUF | 0.6: chart cells that change colour | None: mean MUF | None: chart cells that change colour |
|---|---|---|---|---|
| December 2026 (81) | -3.2% | 3.9% | +9.0% | 7.2% |
| March 2027 (82) | -3.0% | 3.2% | +8.7% | 6.4% |
| June 2027 (77) | -1.5% | 2.5% | +4.2% | 3.6% |
| December 2029 (18) | -1.1% | 0.7% | +3.1% | 1.5% |

So 0.6 or 0.7 matters little. No scaling makes the higher bands look clearly better than either.

Monthly predicted numbers come from NOAA's free file, which currently runs to December 2030. A copy ships with the program for offline use, and a typed number always takes priority. "Update" downloads the public file and sends nothing about the user.

### 5.3 Wording

Every result carries the label "Monthly median prediction". Reliability is worded as "days in the month".

### 5.4 Antennas

Version 1 offers a short, plain list: horizontal dipole, vertical, yagi, inverted L, isotropic, the general broadcast antenna and the shortwave whip. Height, length and direction can be edited where the engine allows it. The engine's other sample types sit under "Advanced", and users can import their own VOACAP antenna files.

The ground settings and the gain formula used by each engine antenna type will be checked against the VOACAP documentation before the friendly names are attached.

## 6. How it is built

### 6.1 Parts

```
  Window (PySide6)
     |  inputs                 ^ results
     v                         |
  Prediction service: request -> jobs -> checked results -> cache
     |
     v
  Engine adapter: writes input, runs voacapl, reads output
     |
     v
  voacapl program + read-only data folder
```

| Folder | Contents |
| --- | --- |
| `engine/` | Pinned copy of voacapl 0.7.7, small patches, build scripts for both systems |
| `src/hfpredictor/model/` | Stations, paths, antennas, modes, conditions; no screen code |
| `src/hfpredictor/engine/` | Input writer, runner, circuit reader, map reader |
| `src/hfpredictor/service/` | Job queue, cancellation, cache |
| `src/hfpredictor/data/` | Places, sunspot numbers, map outlines |
| `src/hfpredictor/ui/` | Window, three tabs, settings |
| `tests/` | Tests and stored reference outputs |
| `packaging/` | Windows and Linux installers |

Each part can be tested without the ones above it. Only `engine/` in the Python code knows VOACAP's file formats, so another engine could replace it.

### 6.2 Running the engine safely

For each run:

1. Create a new, empty job folder in the user's cache area.
2. Write the input file. Reject values that do not fit the fixed-width columns.
3. Start the engine from inside that folder, with relative paths, keyboard input closed and a time limit.
4. Accept the result only if the exit code is zero, the output file exists, it contains every expected hour, frequency and grid point, and no error text appeared.
5. Delete the job folder. If the run failed, keep it and offer "Save problem report".

The engine data folder is read-only and shared by all runs. Tested: a circuit and a map both ran with it locked.

If the app folder and the cache are on different Windows drives, relative paths do not work. In that case the 5 MB of required data is copied beside the job folders once.

### 6.3 Many runs at once

- Map jobs run in parallel on all processor cores but one, at low priority.
- A circuit request goes ahead of waiting map jobs.
- Every request has a number. When inputs change, the old request is cancelled and any late result from it is dropped.
- Only the main thread changes the screen. Background workers hand over finished, unchangeable results.
- Closing the program stops the engine copies it started, and no others.

### 6.4 Saved results

Finished maps are kept so that replay is immediate. The key covers every input that affects the answer: both ends, month, hour, frequency, sunspot number after scaling, power, antenna file contents, noise, angle, method, required SNR, reliability, grid size, direction and engine version. Changing any of these gives a new key, so an old map cannot be shown for new inputs. The store has a size limit and removes the least recently used maps first.

### 6.5 Controls while a calculation runs

| Action | What happens |
| --- | --- |
| Change any input | Current results are greyed and marked "out of date"; the old request is cancelled and a new one starts |
| Press Play | Plays the hours that are ready and waits at the first missing one |
| Switch tab or Ham/SWL | Allowed; each tab keeps its own request |
| Update sunspots | New numbers apply to the next request; affected results are marked out of date |
| Edit or import an antenna | The change makes a new key; runs already started use their own copy |
| Close the window | Runs are cancelled, then the program exits |

### 6.6 Data supplied with the program

| Data | Source | Note |
| --- | --- | --- |
| Ionosphere, noise and antenna files | VOACAP package | Same files that Debian distributes |
| Cities, DXCC list | VOACAP package | Old; checked for missing or renamed entries |
| Broadcast transmitter sites (about 650) | VOACAP package, 2005/2006 | Old; useful as a starting list |
| Map outlines | Natural Earth | Public domain |
| Sunspot numbers | NOAA | Copy included, updated on request |

### 6.7 Licence

GPL-3 for this program, the licence in the GitHub repository. The bundled VOACAP engine keeps its own terms (`engine/voacapl/LICENSE`). PySide6 is used under its LGPL terms. No code is taken from `pythonprop`, which is GPL-2. A notices file lists every component.

## 7. Stages

Each stage ends with something that can be run and judged.

### Stage 0: engine

Build script for both systems, pinned source, stored reference outputs, comparison test.
**Done when:** both builds pass the comparison, the Windows one on GitHub's Windows machine as well as under Wine, and the engine behaviours in section 2 each have a test.

### Stage 1: circuit

Model, input writer, runner, circuit reader, Circuit tab, places, sunspots, settings.
**Done when:** a path can be entered and its chart read; numbers on screen equal the engine's output file; five sample paths have been compared with VOACAP Online; a first test package starts on both systems.

### Stage 2: coverage map

Map jobs, cache, both directions, animation, two projections, export.
**Done when:** the current hour appears in about a second for one frequency on this PC; changing an input during a run never leaves an old map on screen; map values match the Circuit tab at the same place, within the engine's rounding.

**Found while building:**

- The engine takes only whole numbers for sunspots and required SNR in maps. Both tabs now use whole numbers, so that they agree.
- In "Where am I heard?" maps, the engine pointed every receiving antenna in the world the same way. In "What can I hear?" maps by the long path, it pointed transmitters along the short path. Both are corrected in our copy of the engine, see `engine/SOURCE.md`.
- A grid point is every 6 degrees of longitude and 3 of latitude. The numbers shown when hovering are those of the nearest one.

### Stage 2b: MUF now

A second line on the lower Circuit chart: the usable frequency on this path today, from live measurements of the ionosphere, beside VOACAP's monthly one. It never changes VOACAP's numbers. Like space weather (section 4.5), it is fetched only when asked, shows its own time, and disappears when old.

**Source:** NOAA's [GloTEC](https://www.swpc.noaa.gov/products/glotec) map, made every 10 minutes from satellite navigation signals. It gives the density and height of the F2 layer every 5 degrees of longitude and 2.5 of latitude. NOAA/NWS information is [in the public domain](https://www.weather.gov/disclaimer) unless noted otherwise, and may be used without charge if NOAA's endorsement is not implied. One map is 2.5 MB. Some maps have a few points marked -999; these get the average of the points around them and count as not measured. The ionosondes of [GIRO](https://giro.uml.edu/didbase/RulesOfTheRoad.html), which KC2G's maps use, are licensed for non-commercial use only, which does not fit a GPL program.

**Method:** [ITU-R P.1240-2](https://www.itu.int/rec/R-REC-P.1240/en) for the frequency and P.1239 for the E layer. The F1 layer is left out. Two hops by the E layer use their real length, as in P.533, not the fixed 2,000 km of P.1240. A hop may not leave below the lowest angle, as in VOACAP. Waves are taken to turn back 1.2 times as high as the layer's peak; this value was chosen so that the number of hops changes at the same distance as in VOACAP.

**Checked on 31 December 2026:**

| Question | Result |
| --- | --- |
| Same ionosphere, same MUF as VOACAP? | Yes: nine paths from 1,500 km to the long way round to Tokyo, June and December. Middle ratio 0.98, average difference 6%. Without this check a difference on the chart could be one of method. |
| Does it match real ionosondes? | At 18 stations within 40 minutes, for 3,000 km: middle ratio 1.01, average difference 14%. It was up to 28% too low in South America, where the MUF was very high. |
| And VOACAP's monthly value at those stations? | The ionosondes were 12% below it, so conditions were below the month's middle. |

**How it is shown:** a diamond at the time of the map, and a dashed line through the maps fetched in the last day. It comes with the button for space weather. It is hidden after two hours, and when another month is chosen. Where NOAA had no measurements the program says so.

### Stage 2c: heard lately (Reverse Beacon Network)

About 300 receivers worldwide report the CW signals they hear, 440,000 on 29 December 2026. A mark on the Circuit chart shows the bands and hours at which signals really were heard between the areas around both ends, on how many of the last days, beside the prediction for them.

- RBN's "db" value is not a signal-to-noise ratio: it compares a 50 Hz slice with everything in up to 200 kHz, scaled to 500 Hz. It falls when a band is busy. So it is never put into VOACAP or compared with its SNR; only "heard" is used.
- Not heard does not mean closed: perhaps nobody was sending or listening. The chart shows "heard" or nothing, never "closed".
- Source: the daily files, about 5 MB each and up to 12 MB in a contest, for the last three days. RBN says its data are "freely available for study and analysis" and asks for ideas and results in return. It asks end users not to connect to its live feed, so that is not used.
- Fetched only when asked. Call signs are not kept, only counts by area, band and hour.
- RBN's own status page gives the grid square of nearly every receiver, about 98% of the reports of 29 December.
- The files name each sender's country, not its position. A sender counts as at the middle of its country, or of its call area in the United States, Canada, Russia, Brazil and Australia. Special call signs with two digits together, such as RT27NY, are left out in those countries.
- "Near an end" is within 1,000 km, or a fifth of the path if that is less. Paths under 1,500 km are not judged. Reports in either direction count.
- A call sign reported only once in a day on a band is not believed: it is often a misread one. Three American senders are needed, because many keep their call sign when they move.
- Only Morse counts. There are no marks for the long path, another month or the broadcast bands, and the window says why.

**Checked:** for 29 December the marks on four paths were the same as a separate, direct count from the file.

**VOACAP and the NCDXF beacons, 29 December 2026.** 14 beacons and the 78 receivers that reported at least three of them, each hour and band, 87,552 cases. Both ends as vertical antennas, 100 W, 24 dB in 1 Hz needed, sunspot number 57:

| VOACAP's reliability | Cases | Mean prediction | Heard |
|---|---|---|---|
| under 1% | 53,559 | 0% | 1% |
| 1 to 10% | 13,510 | 4% | 4% |
| 10 to 30% | 11,715 | 18% | 9% |
| 30 to 50% | 3,651 | 37% | 17% |
| 50 to 70% | 2,718 | 59% | 30% |
| 70 to 90% | 1,739 | 78% | 41% |
| 90% or more | 660 | 94% | 62% |

The order is right: the better the prediction, the more was heard. The numbers are higher than what was heard. Part of that may be receivers that were not listening on the band in that hour, and real antennas and noise are not known. One day cannot settle it, so nothing in the program is adjusted.

**Also:** the NCDXF beacons are in the same files, 12,861 reports on that day. Their positions and power are published, so they can test VOACAP itself on known paths.
**Done when:** counts agree with a direct count from the day file; a path with no reports looks exactly as before; the beacon test is written down here.

### Stage 3: group chart

Up to 18 paths, clock following, look-ahead, saved groups.
**Done when:** a full 18-path group recalculates in under two seconds on this PC.
**Measured:** 0.94 and 0.98 s for 18 paths of 9 bands, 24 hours each.

### Stage 4: release 1.0

Windows installer, Linux AppImage and `.deb`, short user guide, notices file.
- **Windows:** an Inno Setup installer, for one user, without an administrator. Installing over an older version replaces it.
- **Linux:** the AppImage tools are fetched in fixed versions and checked. The `.deb` names the system libraries it needs.
- **Guide:** `src/hfpredictor/data/guide.md`, behind the "Guide" button and on GitHub.
- **Tests:** every push installs, runs and removes the packages, the Linux ones in a new Ubuntu 24.04 container without a network.
- Saved places, groups and settings stay after uninstalling. The guide says where they are.

**Done when:** each package installs, runs offline and uninstalls cleanly on a system with no Python or Fortran, and a volunteer has tried the Windows one.

### After 1.0, in this order

1. **What can I hear now?** Broadcast schedules from EiBi, whose terms allow free use in other programs, ranked by prediction. HFCC details such as power and beam direction only after its terms are checked.
2. **Beacon chart.** The NCDXF/IARU beacons with the 10-second sequence. The bundled list is out of date (VE8AT has moved), so it needs the current official list.
3. **CIRAF zones** drawn on the map. The engine package includes the test points; zone outlines need a source.
4. **Antenna charts.** Vertical pattern against the predicted takeoff angles.

## 8. Testing

- **Engine:** compare each build with stored output, value by value, with a written tolerance.
- **Input and output files:** fixed-width limits, southern and western coordinates, the date line, the poles, empty bands, damaged and cut-off files.
- **Faults:** missing antenna, engine waiting for a key, time-out, full disk, long folder names, accented user names.
- **Timing and overlap:** change inputs during runs, cancel, close the window, press every control mid-run. These tests use a stand-in engine with controllable delays so they are repeatable.
- **Cache:** change each input in turn and check that the key changes.
- **Screens:** start each tab without a display in automated tests, then check by hand on Linux. Windows is covered as described below.
- **Accuracy:** compare with VOACAP Online on fixed paths. This checks the setup, not VOACAP itself.

Slow tests are split so they can run side by side.

### Windows without a Windows PC

1. **On this PC:** run the Windows engine under Wine after every engine change. This already works. Wine may not run the full program, so nothing depends on that.
2. **On GitHub's Windows machine:** run all the tests, build the installer, install it, start the program, calculate one path and one map, save a screenshot of each tab, and uninstall. The installer must be built there, because the packaging tool cannot make a Windows program on Linux.
3. **By a person:** a volunteer tries a beta. Automated tests cannot judge screen scaling, fonts, smooth animation or the security warning.

If no volunteer is found, the Windows version is released marked "beta" and the Linux version as 1.0.

## 9. Risks

| Risk | Response |
| --- | --- |
| The engine behaves differently on real Windows than under Wine | Run the stage 0 tests on GitHub's Windows machine before building the screens |
| Nobody on the project uses Windows, so display and installer faults could be missed | Automated start-up test with screenshots on every change; a volunteer tries a beta before 1.0 |
| Unsigned Windows installer shows a security warning | Explain it in the guide; a signing certificate costs money and is a later choice |
| Sunspot scaling choice shifts results | Show both numbers, offer all three options, measure the effect in stage 1 |
| Old place lists | Show the list date; allow typed coordinates and grid squares |
| Engine fault on unusual input | Separate process, checked output, saved problem report |

## 10. Decisions

**Agreed:** Windows and Linux; VOACAP; Python with PySide6; original engine bundled as a separate program; Ham/SWL switch; Circuit, Coverage map and Group chart first; offline use; own name and look; installers for both systems.

**Calls made in this plan, to confirm or change:** 0.7 sunspot scaling by default; 80 m to 10 m only; AppImage and `.deb` for Linux; low-priority map jobs on all cores but one; order of the later features.

**Still needed from Gary:**

1. A volunteer with Windows to try the beta, before 1.0. Gary has no Windows PC.

**Left to the builder:** chart drawing details, exact colours, file layout inside each folder, wording of messages.

## 11. Sources

- ACE-HF features: <https://hfradio.org/ace-hf/>, <https://hfradio.org/ace-hf/ace-hf-swl-review.html>, <https://hfradio.org/ace-hf/ace-hf-ham-review.html>
- ACE-HF interface complaints: <https://mail.ncdxf.org/beacon/programs/ACE-HF.html>
- End of ACE-HF support (forum post): <https://www.worldwidedx.com/threads/propagation-software-ace-hf.267398>
- Engine: <https://github.com/jawatson/voacapl>
- VOACAP input advice: <https://www.voacap.com/2023/voacap-windows-input.html>
- FT8 and WSPR requirements: <https://voacap.blogspot.com/2018/04>
- Sunspot scaling: ITU-R P.371-9, <https://www.itu.int/dms_pubrec/itu-r/rec/p/R-REC-P.371-9-202308-I!!PDF-E.pdf>; SILSO, <https://www.sidc.be/SILSO/newdataset>
- Live ionosphere maps, possible source: <https://hamsci.org/sites/default/files/publications/2021_HamSCI/20210320_1700z-Andrew_Rodland_KC2G.pdf>
- Reverse Beacon Network: data, <https://www.reversebeacon.net/raw_data/>; live feed, <https://www.reversebeacon.net/pages/Telnet+servers+30>; meaning of its signal value, <https://github.com/N7DR/rbn-analysis>
- Space weather: <https://services.swpc.noaa.gov/text/wwv.txt>, <https://services.swpc.noaa.gov/products/noaa-scales.json>; effects on HF, <https://www.spaceweather.gov/noaa-scales-explanation>
- Sunspot predictions: <https://services.swpc.noaa.gov/json/solar-cycle/predicted-solar-cycle.json>
- Broadcast schedules: <http://www.eibispace.de/dx/README.TXT>
- Beacons: <https://www.ncdxf.org/beacon/beaconschedule.html>
- Map outlines: <https://github.com/nvkelso/natural-earth-vector/blob/master/LICENSE.md>
- Other engines: <https://github.com/jonathanmcsweet/hfcast-engine>, <https://github.com/skyelaird/dvoacap-python>
- SW Finder: <https://github.com/kq6up/swfinder>
