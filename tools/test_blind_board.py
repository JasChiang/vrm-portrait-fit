"""Exercise anonymous board output against temporary synthetic images."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image, PngImagePlugin


SCRIPT = Path(__file__).resolve().parents[1] / ".agents/skills/vrm-portrait-fit/scripts/blind_board.py"


class BlindBoardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "result"
        self.ref = self.picture("private-reference", "red")
        self.now = self.picture("private-current", "green")
        self.old = self.picture("private-previous", "blue")

    def picture(self, name, color, size=(96, 64)):
        path = self.root / (name + ".png")
        meta = PngImagePlugin.PngInfo()
        meta.add_text("Author", name)
        exif = Image.Exif()
        exif[315] = "private artist"
        Image.new("RGBA", size, color).save(path, pnginfo=meta, exif=exif)
        return path

    def cli(self, *views, reject=False):
        args = [sys.executable, "-B", SCRIPT, self.out]
        for view in views:
            args.extend(["--view", *view])
        result = subprocess.run(args, cwd=self.root, capture_output=True, timeout=20)
        self.assertEqual(result.returncode != 0, reject, result.stderr)

    def key(self):
        return json.loads((self.out / "key.json").read_text())

    def test_first_version_no_filler_metadata_or_resizing(self):
        small = self.picture("small", "orange", (40, 20))
        original = small.read_bytes()
        self.cli([self.ref, small])
        self.assertEqual(self.key(), {"A": "current"})
        self.assertEqual(original, small.read_bytes())
        with Image.open(self.out / "boards/01.png") as im:
            self.assertFalse(im.info)
            self.assertFalse(im.getexif())
            self.assertEqual(im.width, 192)
            self.assertEqual(im.getpixel((48, im.height-32)), (255, 0, 0))
            self.assertEqual(im.getpixel((97, im.height-32)), (255, 255, 255))
            self.assertIn((40*20, (255, 165, 0)), im.getcolors(im.width * im.height))

    def test_order_matches_private_key_across_views(self):
        second = [self.picture(k, c) for k, c in zip("xyz", ("purple", "grey", "cyan"))]
        views = [[self.ref, self.now, self.old], second]
        self.cli(*views)
        key = self.key()
        self.assertEqual(set(key), {"A", "B"})
        self.assertEqual(set(key.values()), {"current", "previous"})
        folder = self.out / "boards"
        self.assertEqual(sorted(f.name for f in folder.iterdir()), ["01.png", "02.png"])
        for n, inputs in enumerate(views, 1):
            names = dict(zip(("Ref", "current", "previous"), inputs))
            with Image.open(folder / f"{n:02d}.png") as im:
                for i, name in enumerate(("Ref", key["A"], key["B"])):
                    crop = im.crop((i*96, im.height-64, (i+1)*96, im.height))
                    with Image.open(names[name]) as source:
                        self.assertEqual(crop.tobytes(), source.convert("RGB").tobytes())

    def test_incomplete_inconsistent_and_duplicate_views_leave_no_output(self):
        pair = [self.ref, self.now]
        copy = self.picture("different-metadata", "green")
        for invalid in ([self.ref], [self.ref, self.root / "missing.png"], [self.ref, copy, self.old]):
            self.cli(pair, invalid, reject=True)
            self.assertFalse(self.out.exists())
        self.cli([self.ref, self.now, copy], reject=True)
        self.assertFalse(self.out.exists())

    def test_existing_output_is_untouched(self):
        self.out.mkdir()
        prior = self.out / "key.json"
        prior.write_text("preserve")
        self.cli([self.ref, self.now], reject=True)
        self.assertEqual(prior.read_text(), "preserve")
        self.assertFalse((self.out / "boards").exists())


if __name__ == "__main__":
    unittest.main()
