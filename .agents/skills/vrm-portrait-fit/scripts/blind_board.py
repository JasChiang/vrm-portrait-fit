"""Make local blind-review boards from clean, registered views. Keep key.json private."""
import argparse
import json
from pathlib import Path
import secrets
import tempfile

from PIL import Image, ImageDraw, ImageFont, ImageOps


def read_pixels(path):
    with Image.open(path) as src:
        if getattr(src, "is_animated", False):
            raise ValueError("Use static frames for each view")
        return ImageOps.exif_transpose(src).convert("RGBA")


def board(paths, labels):
    images = [read_pixels(path) for path in paths]
    width = max(48, *(im.width for im in images))
    height = max(im.height for im in images)
    # Copy only the visible pixels into a fresh canvas. Do not carry metadata across.
    tiles = []
    for im in images:
        tile = Image.new("RGB", (width, height), "white")
        tile.paste(im, ((width-im.width)//2, (height-im.height)//2), im)
        if any(tile == other for other in tiles):
            raise ValueError("Duplicate visible pixels in a view")
        tiles.append(tile)
    result = Image.new("RGB", (width * len(images), height + 36), "white")
    draw = ImageDraw.Draw(result)
    try:
        font = ImageFont.load_default(size=19)
    except TypeError:  # Pillow before 10.1
        font = ImageFont.load_default()
    for column, label in enumerate(labels):
        x = column * width
        draw.text((x + (width - draw.textlength(label, font=font)) // 2, 6), label,
                  fill="black", font=font)
        result.paste(tiles[column], (x, 36))
    return result


def make_boards(dest, views):
    if not views or len(views[0]) not in (2, 3) or any(len(v) != len(views[0]) for v in views):
        raise ValueError("Every --view needs REF CURRENT and optionally PREVIOUS, in the same order")
    if dest.exists() or dest.is_symlink():
        raise FileExistsError("Choose a new output directory")
    order = list(range(1, len(views[0])))
    secrets.SystemRandom().shuffle(order)
    key = {label: ("current" if i == 1 else "previous") for label, i in zip("AB", order)}
    # Build all views before claiming the destination, even if the last view fails.
    with tempfile.TemporaryDirectory(dir=dest.parent) as scratch:
        folder = Path(scratch) / "boards"
        folder.mkdir()
        for n, view in enumerate(views, 1):
            paths = [view[0], *(view[i] for i in order)]
            board(paths, ["Ref", *key]).save(folder / f"{n:02d}.png")
        dest.mkdir()
        with (dest / "key.json").open("x", encoding="utf-8") as f:
            json.dump(key, f, indent=2)
            f.write("\n")
        folder.rename(dest / "boards")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_dir", type=Path)
    parser.add_argument("--view", nargs="+", action="append", required=True,
                        help="REF CURRENT [PREVIOUS], repeat for each view")
    args = parser.parse_args()
    try:
        make_boards(args.new_dir, args.view)
    except (ValueError, OSError, Image.DecompressionBombError) as exc:
        parser.error(str(exc))
    print("Share only boards/ with the reviewer. Keep key.json private.")


if __name__ == "__main__":
    main()
