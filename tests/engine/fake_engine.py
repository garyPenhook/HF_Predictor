"""Stand-in engine. The first line of the input says how to behave."""

import sys
import time
from pathlib import Path

args = [arg for arg in sys.argv[1:] if not arg.startswith("-")]
is_map = len(args) > 1
source = Path("map.voa" if is_map else "voacapx.dat")
behaviour, _, value = source.read_text().splitlines()[0].partition(" ")
data = Path(args[0])

if behaviour == "sleep":
    time.sleep(float(value))
elif behaviour == "exit":
    print("went wrong", file=sys.stderr)
    sys.exit(int(value))
elif behaviour == "silent":
    sys.exit(0)
elif behaviour == "wait-for-key":
    value = f"stdin={sys.stdin.read()!r}"
elif behaviour == "empty":
    Path("voacapx.out").touch()
    sys.exit(0)
elif behaviour == "data":
    value = f"{args[0]}|{(data / 'marker.txt').read_text()}"
elif behaviour == "maps":
    for number in range(1, int(value) + 1):
        Path(f"map.vg{number}").write_text(f"{args[1]} {number}\n")
    sys.exit(0)

if behaviour != "sleep":
    Path("voacapx.out").write_text(f"{value}\nEND\n")
if behaviour == "stdout":
    print(" Error=    2 OPENing antenna file")
elif behaviour == "pause":
    print("PAUSE error in readant", file=sys.stderr)
elif behaviour == "stop":
    print("STOP EOF read in monitr", file=sys.stderr)
elif behaviour == "note":
    print("Note: The following floating-point exceptions are signalling: IEEE_UNDERFLOW_FLAG", file=sys.stderr)
