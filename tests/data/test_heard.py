"""Reports of the Reverse Beacon Network: counting them, and finding a path's."""

import io
import zipfile
from collections import Counter
from datetime import date

import pytest

from hfpredictor.data.heard import (
    RECEIVERS_URL,
    HeardStore,
    _area,
    read_day,
    read_receivers,
)
from hfpredictor.data.places import Place
from hfpredictor.model.circuit import BROADCAST_BANDS, HAM_BANDS, Band
from hfpredictor.model.location import Location, parse_grid

TODAY, DAY = date(2026, 12, 30), date(2026, 12, 29)
BOSTON, MUNICH = parse_grid("FN42"), parse_grid("JN58")
PLACES = [
    Place("DL Germany", "country", Location(51, 10)),
    Place("K United States", "country", Location(38, -97)),
    Place("3D2 Fiji", "country", Location(-18, 178)),
    Place("3D2 Rotuma", "country", Location(-12, 177)),
]
HEADER = "callsign,de_pfx,de_cont,freq,band,dx,dx_pfx,dx_cont,mode,db,date,speed,tx_mode"
RECEIVERS = {"DL1AAA": "JN58", "DL2BBB": "JN48", "W1CCC": "FN42"}


def row(receiver, sender, country, hour, band="20m", day=DAY, mode="CW"):
    return (
        f"{receiver},X,EU,14020,{band},{sender},{country},EU,CQ,20,{day} {hour:02d}:10:00,25,{mode}"
    )


def packed(*rows, header=HEADER, files=1):
    memory = io.BytesIO()
    with zipfile.ZipFile(memory, "w") as archive:
        for number in range(files):
            text = "\n".join([header, *rows, f"({len(rows)} rows)"])
            archive.writestr(f"{number}.csv", text)
    return memory.getvalue()


def page(receivers=RECEIVERS):
    known = receivers | {f"ZZ{n}Z": "AA00aa" for n in range(30)}
    return "".join(
        f'<tr class="x">\n<td><a href="/dxsd1.php?f=0&c={call}&t=de">\n{call} </a> </td>'
        f"<td>40m</td>\n<td>{grid}</td><td>EU</td></tr>"
        for call, grid in known.items()
    ).encode()


@pytest.fixture
def store(tmp_path):
    return HeardStore(tmp_path / "heard", PLACES, no_network)


def no_network(url, **options):
    raise OSError("no network")


def americans(hour, count=3, receiver="DL1AAA", band="20m"):
    return [row(receiver, f"K1A{chr(65 + n)}", "K", hour, band) for n in range(count)] * 2


def on_path(store, *rows, one=BOSTON, other=MUNICH, bands=HAM_BANDS):
    return store.on_path([read_day(DAY, packed(*rows), RECEIVERS)], one, other, bands)


def test_receivers():
    found = read_receivers(page({"DL0LA": "JN68CM", "W3LPL-2": "fm19lh", "K2PO%2F7": "CN85"}))
    assert found["DL0LA"] == "JN68" and found["W3LPL-2"] == "FM19"
    assert found["K2PO/7"] == "CN85"
    with pytest.raises(ValueError):
        read_receivers(b"<html>closed</html>")


def test_both_directions_count(store):
    twenty = 4
    west_to_east = on_path(store, *americans(13))
    assert west_to_east.counts == {(13, twenty): 1}
    east_to_west = on_path(store, *[row("W1CCC", "DL5XYZ", "DL", 14)] * 2)
    assert east_to_west.counts == {(14, twenty): 1}
    # and the path may be entered either way round
    assert on_path(store, *americans(13), one=MUNICH, other=BOSTON) == west_to_east


def test_other_areas_do_not_count(store):
    rows = [
        *[row("DL1AAA", f"K6A{x}", "K", 13) for x in "ABC"] * 2,  # California
        *[row("DL1AAA", "3D2AA", "3D2", 13)] * 2,  # two islands far apart
        *[row("DL1AAA", "VE1AAA", "VE", 13)] * 2,  # counts: Nova Scotia is near Boston
        *[row("ZZ9ZZZ", "DL5XYZ", "DL", 14)] * 2,  # no known position
    ]
    assert on_path(store, *rows).counts == {(13, 4): 1}
    assert on_path(store, *rows[:-4], *rows[-2:]).counts == {}


def test_a_call_reported_once_is_not_believed(store):
    assert on_path(store, row("W1CCC", "DL5XYZ", "DL", 14)).counts == {}
    twice = [row("W1CCC", "DL5XYZ", "DL", 14), row("DL1AAA", "DL5XYZ", "DL", 9)]
    assert on_path(store, *twice).counts == {(14, 4): 1}


def test_three_americans_are_needed(store):
    """Many keep their call sign when they move."""
    assert on_path(store, *americans(13, count=2)).counts == {}
    # The same two at two receivers are still two.
    both = americans(13, count=2) + americans(13, count=2, receiver="DL2BBB")
    assert on_path(store, *both).counts == {}


def test_portable_call_signs(store):
    rows = [row("DL1AAA", f"K6A{x}/1", "K", 13) for x in "ABC"] * 2
    assert on_path(store, *rows).counts == {(13, 4): 1}


def test_bands_are_matched_by_frequency(store):
    rows = americans(13)
    assert on_path(store, *rows, bands=BROADCAST_BANDS).counts == {}
    typed = (Band("7.05 MHz", 7.05), Band("14.2 MHz", 14.2), Band("14.03 MHz", 14.03))
    assert on_path(store, *rows, bands=typed).counts == {(13, 1): 1, (13, 2): 1}


def test_near_ends_are_not_judged(store):
    assert on_path(store, *americans(13), other=parse_grid("FN31")) is None


def test_days_are_counted(store):
    first = read_day(DAY, packed(*americans(13)), RECEIVERS)
    second = read_day(DAY, packed(*americans(13), *americans(15)), RECEIVERS)
    found = store.on_path([first, second], BOSTON, MUNICH, HAM_BANDS)
    assert found.counts == {(13, 4): 2, (15, 4): 1}


def test_counts_agree_with_a_direct_count():
    rows = [
        row(receiver, f"DL{n % 7}AB", "DL", n % 24, band)
        for n in range(500)
        for receiver, band in (("W1CCC", "20m"), ("DL1AAA", "40m"))
    ]
    direct = Counter()
    for item in {
        (r.split(",")[0], r.split(",")[4], r.split(",")[5], r.split(",")[10][11:13]) for r in rows
    }:
        direct[RECEIVERS[item[0]], "DL", item[1], int(item[3])] += 1
    assert read_day(DAY, packed(*rows), RECEIVERS).senders == dict(direct)


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"<html>",
        packed(header="a,b"),
        packed(files=2),
        packed(row("DL1AAA", "K1A", "K", 13, day=date(2026, 1, 1))),
        packed(row("DL1AAA", "K1A", "K", 13).replace(" 13:", " xx:")),
    ],
)
def test_unusable_files_are_refused(content):
    with pytest.raises(ValueError, match="2026-12-29"):
        read_day(DAY, content, RECEIVERS)


class Network:
    def __init__(self, missing=()):
        self.asked = []
        self.missing = missing

    def __call__(self, url, **options):
        self.asked.append(url)
        if url == RECEIVERS_URL:
            return page()
        day = url[-12:-4]
        if day in self.missing:
            raise OSError(f"{day} not there")
        when = date(int(day[:4]), int(day[4:6]), int(day[6:]))
        return packed(*[row("DL1AAA", "VE1AAA", "VE", 13, day=when)] * 2)


def test_each_day_is_fetched_once(tmp_path):
    network = Network()
    store = HeardStore(tmp_path / "heard", PLACES, network)
    days, problem = store.update(TODAY)
    assert [str(d.day) for d in days] == ["2026-12-27", "2026-12-28", "2026-12-29"]
    assert problem is None and len(network.asked) == 4
    assert store.update(TODAY)[0] == days and len(network.asked) == 4
    later = HeardStore(tmp_path / "heard", PLACES, network)
    assert later.load(TODAY) == days
    later.update(date(2026, 12, 31))
    assert len(network.asked) == 6  # one new day, and the receivers


def test_a_missing_day_does_not_spoil_the_others(tmp_path):
    store = HeardStore(tmp_path, PLACES, Network(missing=["20261229"]))
    days, problem = store.update(TODAY)
    assert len(days) == 2 and "not there" in str(problem)


def test_nothing_at_all_is_an_error(store):
    with pytest.raises(OSError):
        store.update(TODAY)


def test_old_and_damaged_days_are_left_out(tmp_path):
    store = HeardStore(tmp_path, PLACES, Network())
    store.update(TODAY)
    (tmp_path / "2026-12-28.json.gz").write_bytes(b"damaged")
    assert [d.day.day for d in store.load(TODAY)] == [27, 29]
    good = (tmp_path / "2026-12-27.json.gz").read_bytes()
    (tmp_path / "2026-12-29.json.gz").write_bytes(good[:12] + b"\xff" * 20 + good[32:])
    assert [d.day.day for d in store.load(TODAY)] == [27]
    assert len(store.update(TODAY)[0]) == 3  # and they are fetched again
    assert store.load(date(2027, 1, 20)) == []


def test_an_old_file_in_use_does_no_harm(tmp_path, monkeypatch):
    store = HeardStore(tmp_path, PLACES, Network())
    store.update(TODAY)

    def in_use(self, **options):
        raise PermissionError("in use")

    monkeypatch.setattr("pathlib.Path.unlink", in_use)
    assert len(store.load(date(2027, 1, 4))) == 2


@pytest.mark.parametrize(
    ("country", "call", "area"),
    [
        ("DL", "DL1ABC", "DL"),
        ("K", "K1ABC", "K/1"),
        ("K", "W1AW/7", "K/7"),
        ("K", "W7SWL/B", "K/7"),
        ("K", "VE2PID/W7", "K/7"),
        ("VE", "K4ABC/VE3", "VE/3"),
        ("VE", "VC7A", "VE/7"),
        ("VE", "VY1AAA", "VE/VY1"),
        ("VE", "VO2AAA", "VE/VO2"),
        ("VE", "K1ABC/VO1", "VE/VO1"),
        ("VE", "VY0AAA", ""),
        ("UA", "R2ZU", "UA/2"),
        ("UA", "RT27NY", ""),
        ("K", "K/HA8LLK", ""),
    ],
)
def test_call_areas(country, call, area):
    assert _area(country, call) == area


def test_ends_without_a_receiver_are_told(store):
    rows = americans(13)  # heard in Germany only, so there is no receiver near Boston
    assert on_path(store, *rows).remote == ()  # there are reports, so nothing to explain
    ((end, km, grid),) = on_path(store, *rows, bands=BROADCAST_BANDS).remote
    assert (end, grid) == (0, "JN58") and 6000 < km < 6500
    sydney, tokyo = parse_grid("QF56"), parse_grid("PM95")
    assert [end for end, *_ in on_path(store, *rows, one=sydney, other=tokyo).remote] == [0, 1]


def test_only_morse_counts(store):
    rows = [row("W1CCC", "DL5XYZ", "DL", 14, mode="RTTY")] * 2
    assert on_path(store, *rows).counts == {}


def test_no_call_signs_are_kept(tmp_path):
    import gzip

    store = HeardStore(tmp_path, PLACES, Network())
    store.update(TODAY)
    for path in tmp_path.iterdir():
        text = gzip.decompress(path.read_bytes())
        assert b"AAA" not in text and b"VE/1" in text
