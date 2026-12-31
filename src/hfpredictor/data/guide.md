# HF Predictor guide

HF Predictor shows when and where shortwave radio paths should open. The predictions come from VOACAP and describe a typical day of the chosen month. They are not a forecast for today. **All times are UTC.**

## A first prediction

1. Choose **Ham** or **SWL** (shortwave listener). Each keeps its own settings.
2. Enter both ends of the path. An end can be a place, a call sign prefix, a grid square such as IO91wm, or coordinates. The star saves it under a name.
3. Set your power, antennas and mode. The chart follows every change.

## Circuit

Bands run down and hours run across.

- **Good** means it should work on at least as many days as you asked for under "Good means", usually 90%.
- **Marginal** means at least half of the days.
- **Unlikely** means less than that.

Click a square for all its numbers. The lower chart shows the highest frequency that should work (the MUF) and the best band for each hour.

## Coverage map

See where you are heard, or what you can hear. Play steps through the hours or the bands. Click the map to choose the other end of your path. A map can be saved as a picture, or a whole day as an animation.

## Group chart

Compare up to 18 paths at one hour. Set up a path on the left and press **Add path**. Each path keeps its own antennas, power, mode and bands, but the month and sunspots on the left apply to all of them. The chart follows the clock. Move the slider to look ahead. Double-click a path to open it in the Circuit tab.

## What needs the internet

Predictions do not. These do, and only when you ask:

- **Get from NOAA:** today's space weather, and the highest usable frequency on your path right now. "Keep updated" repeats it every 15 minutes.
- **Get heard reports:** lines on the Circuit chart where Morse signals really were heard between the areas around both ends in the last three days. No line does not mean that the band was closed.
- **Update from NOAA:** new sunspot predictions. The supplied ones reach to 2030.

Nothing about you or your station is sent.

## Sunspots

VOACAP was made for an older way of counting sunspots, so today's number is multiplied by 0.7. Both numbers are shown. "Multiply by" changes this.

## If something goes wrong

- **Windows warns about the program:** it is not signed, because a certificate costs money. Choose "More info", then "Run anyway".
- **The AppImage does not start:** allow it to run as a program in its properties. If it asks for FUSE, start it in a terminal with `--appimage-extract-and-run`.
- **"No prediction":** press "Save problem report" and attach the file to an [issue](https://github.com/garyPenhook/HF_Predictor/issues).

## Removing it

Uninstall it as any other program. An AppImage is one file: delete it. Your saved places, groups and settings are kept, in case you install it again. To remove them too, delete these folders:

- Windows: `hf-predictor` in `%LOCALAPPDATA%`
- Linux: `~/.config/hf-predictor` and `~/.cache/hf-predictor`
