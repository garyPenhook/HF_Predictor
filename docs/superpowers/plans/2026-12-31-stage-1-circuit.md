# Stage 1: Circuit Implementation Plan

**Goal:** Enter a path in a window and read a chart of band against hour, with numbers identical to VOACAP's output.

**Architecture:** `model/` has plain frozen values. `engine/` turns a request into input cards and the output back into values. `service/` runs the newest request and drops older ones. `ui/` only shows and collects. Nothing below `ui/` imports Qt.

**Spec:** `docs/DESIGN.md`, sections 4.1, 5, 6, 7 (stage 1) and 8. Added by Gary: several ways to enter each end of the path, one of them a grid square of up to 6 characters.

**Execution:** in one session, without separate agents.

## Decisions from checking the engine

- Long path needs `L` **and** the number 1 on the CIRCUIT card. `L` alone turns the antennas but calculates the short path.
- `FREQUENCY $` takes three decimals.
- Each run gets its own antenna files. This needs a small engine change: an antenna name starting `./` is read from the job folder.
- Yagi is type 34. Type 24 is a dipole with added gain and fires equally backwards.
- Inverted L is left out: type 28 gives 14.7 dBi at 24.9 MHz for a 21 m wire, and no source was found to check it against.
- Labels sent to the engine are always `TX` and `RX`.

## Entering a location

Each end has a choice of **Place**, **Grid square** or **Coordinates**, and one box. Below it the program always shows what it understood, in coordinates and as a 6-character grid square. Changing the choice keeps the location. Any location can be saved under a name, and saved names come first in Place.

- Place: country, call sign prefix, city, or broadcast transmitter site.
- Grid square: 2, 4 or 6 characters, either case. The centre of the square is used.
- Coordinates: `51.5, -0.12`, `51.5N 0.12W`, `51 30 N 0 7 W`, `51°30'N 0°7'W`.

## Review focus

1. Half-typed or wrong location: no prediction, a plain message, and the old chart marked out of date.
2. Both ends the same place: a message, not an engine run.
3. Inputs changed quickly: only the last one is shown.
4. Damaged settings or sunspot file: the program still starts, and the damaged file is kept.
5. Update without internet: a message, and the old numbers stay.

## Tasks

- [x] 1. Locations: grid squares, coordinates, distance (`model/location.py`)
- [x] 2. Requests, antennas, modes, bands (`model/circuit.py`)
- [x] 3. Input cards and output reader (`engine/deck.py`, `engine/circuit.py`); runner gains cancel and extra files
- [x] 4. Places and sunspots (`data/`)
- [x] 5. Newest-request service (`service/predictor.py`)
- [x] 6. Window, location entry, charts, saved settings (`ui/`)
- [x] 7. Test packages for both systems, built and started by GitHub
- [x] 8. Effect of the three sunspot scales, measured and written down
