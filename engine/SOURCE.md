# Engine source

| Item | Value |
| --- | --- |
| Program | voacapl 0.7.7 |
| From | <https://github.com/jawatson/voacapl> |
| Commit | c12a98b348c39f36f2659b8b3aa97b86284c8a1d |
| Licence | US government work, not subject to copyright; later changes CC0. See `voacapl/LICENSE`. |

The files are copies with these changes:

| File | Change | Why |
| --- | --- | --- |
| `voacapw/voacapw.for` | Added the missing path separator before `database` | The engine never found `north_pole.txt` and silently used 78.5 N instead of the file's 79.5 N |
| `wp10dwin/readant.for` | An antenna name starting `./` is read from the run folder | Lets each run use its own antenna files while the data folder stays read-only |
| `voacapw/gain.for` | In a map, a negative receiver bearing points every receiving antenna at the transmitter | Otherwise all receivers in the world point the same way, and a dipole or yagi gives wrong strengths |
| `voacapw/hfarea.for` | In a "what can I hear" map by the long path, transmitters are aimed along the long path | They were aimed along the short path, about 18 dB wrong with a yagi |
| `voacapw/areamap.for` | The same separator fix, twice | It could not find a default `areafreq.dat` |
| `voacapw/areamap.for` | Removed the deletion of old `.vg?` files | It used a length that was never set, read outside the text, and could delete files beside the data folder. Each run has a new folder, so there is nothing to delete |

Upstream 0.7.7 and Debian's package have these faults, so their numbers differ slightly from this build.

- `voacapl/src/`: only the files that upstream's makefiles compile, and their include files. The GPL-3 programs `dst2csv.f90` and `dst2ascii.f90` are not included, so the first lines of `voacapl/LICENSE` do not apply here. Upstream has `invcon.for` in two folders with identical contents; only the `voacapw` copy is kept.
- `coeffs/`: ionosphere coefficients as text, and the two upstream programs that turn them into the binary files the engine reads.
- `data/`: antennas, engine database and place lists.

## Build

```
python3 engine/build.py                    # Linux, or Windows when run on Windows
python3 engine/build.py --target windows   # Windows program built on Linux
```

Needs gfortran. The Windows build on Linux also needs `gfortran-mingw-w64-x86-64` (Debian package name). `--fc` gives another compiler command.

Results go to `build/engine/<target>/`: the program and its `data` folder.
