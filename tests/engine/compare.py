"""Compare engine outputs value by value."""

import re
from itertools import accumulate, pairwise

# Column widths of a map row, from outarea.for: 2i3, 2f10.4, 24a6
MAP_FIELDS = list(pairwise(accumulate([0, 3, 3, 10, 10] + [6] * 24)))


def rows(text: str) -> list[list[str]]:
    """Split into fields, leaving out lines that name the build or the antenna files."""
    return [
        line.replace("\\", "/").lower().split()
        for line in text.splitlines()
        if line.strip() and "VOACAP" not in line and "ANTENNA" not in line
    ]


def differences(expected: str, actual: str) -> tuple[int, float]:
    """Return the number of differing rows and the largest numeric difference.

    Anything that differs in shape or in a word is an infinite difference.
    """
    first, second = rows(expected), rows(actual)
    if len(first) != len(second):
        return abs(len(first) - len(second)), float("inf")
    count, largest = 0, 0.0
    for one, two in zip(first, second):
        if one == two:
            continue
        count += 1
        if len(one) != len(two):
            return count, float("inf")
        for left, right in zip(one, two):
            if left != right:
                try:
                    largest = max(largest, abs(float(left) - float(right)))
                except ValueError:
                    return count, float("inf")
    return count, largest


def map_differences(expected: str, actual: str) -> list[tuple[int, str]]:
    """List each differing map value: its size in units of the last digit, and where.

    Map values can touch their neighbours, so fields are taken by position.
    """
    first, second = expected.splitlines(), actual.splitlines()
    if len(first) != len(second):
        raise AssertionError(f"{len(first)} rows expected, got {len(second)}")
    found = []
    for one, two in zip(first[1:], second[1:]):  # the first line names the build
        if len(one) != len(two):
            raise AssertionError(f"Row lengths differ:\n{one}\n{two}")
        for start, end in MAP_FIELDS:
            left, right = one[start:end], two[start:end]
            if left != right:
                try:
                    units = abs(int(left.replace(".", "")) - int(right.replace(".", "")))
                except ValueError:
                    raise AssertionError(f"Rows differ:\n{one}\n{two}") from None
                found.append((units, f"point {one[:26]} column {start}: {left} {right}"))
    return found


def assert_same_map(expected: str, actual: str) -> None:
    """Allow 1 unit in the last digit, or 2 at the poles.

    Bearings have no meaning at a pole, so rounding in the computer's maths
    library shows up more there.
    """
    too_far = [
        where
        for units, where in map_differences(expected, actual)
        if units > (2 if re.search(r" -?90\.0000 ", where) else 1)
    ]
    assert not too_far, too_far
