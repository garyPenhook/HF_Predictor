#!/usr/bin/env python3
"""Draw the program's icon: a signal hopping between the ionosphere and the ground.

Run by hand after changing it. The results are kept in the source folder.
"""

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SIZE = 1024


def draw() -> Image.Image:
    picture = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    pen = ImageDraw.Draw(picture)
    pen.rounded_rectangle((32, 32, 992, 992), 200, fill="#1b3a5c")
    ground = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(ground).ellipse((-500, 700, 1524, 2724), fill="#3f9b6c")
    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle((32, 32, 992, 992), 200, fill=255)
    picture.paste(ground, (0, 0), Image.composite(ground.getchannel("A"), mask, mask))
    pen.arc((-400, 200, 1424, 2024), 237, 303, fill="#8fc3f7", width=44)
    points = [(170, 770), (340, 262), (512, 706), (684, 262), (854, 770)]
    pen.line(points, fill="#ffb347", width=60, joint="curve")
    for x, y in points:
        pen.ellipse((x - 30, y - 30, x + 30, y + 30), fill="#ffb347")
    for x, y in (points[0], points[-1]):
        pen.ellipse((x - 62, y - 62, x + 62, y + 62), fill="#ffffff")
    return picture


def main() -> None:
    picture = draw()
    small = picture.resize((256, 256), Image.Resampling.LANCZOS)
    small.save(ROOT / "src" / "hfpredictor" / "data" / "icon.png", optimize=True)
    sizes = [(size, size) for size in (16, 24, 32, 48, 64, 128, 256)]
    small.save(ROOT / "packaging" / "icon.ico", sizes=sizes)


if __name__ == "__main__":
    main()
