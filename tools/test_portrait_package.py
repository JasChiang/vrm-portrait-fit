"""Test packaging in an isolated copy. Optionally exercise local VRM/VRMA exports."""
import argparse
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import warnings
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SKILL = Path(".agents/skills/vrm-portrait-fit")
BUILDER = Path("tools/package_portrait_skill.py")
SINGLE = Path("share/single/vrm-portrait-fit/SKILL.md")
ARCHIVE = Path("share/vrm-portrait-fit.zip")
WORKFLOW = Path("share/vrm-portrait-workflow.zip")
ASSETS_ROOT = None


class PortraitPackage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.skill = self.work / SKILL
        self.single = self.work / SINGLE
        self.archive = self.work / ARCHIVE
        shutil.copytree(ROOT / SKILL, self.skill, symlinks=True)
        (self.work / BUILDER.parent).mkdir()
        for name in (BUILDER, "AGENTS.md", "tools/release.py"):
            shutil.copyfile(ROOT / name, self.work / name)

    def build(self, *args, error=None):
        p = subprocess.run([sys.executable, BUILDER, *args], cwd=self.work, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0 if error is None else 1, (p.stdout, p.stderr))
        if error:
            self.assertIn(error, p.stderr)

    def test_sync_and_reproducibility(self):
        self.build("--check", error="Missing or stale")
        self.assertFalse((self.work / "share").exists())
        self.build()
        single = self.single.read_text(encoding="utf-8")
        for term in ("references/", "scripts/", "## 選用工具", "鈴音", "凪", "汐里", "璃星", "/Users/"):
            self.assertNotIn(term, single)
        for chapter in ("production-checks", "character-fit", "face-camera", "contour-pass", "head-neck", "hair-colour", "body-motion"):
            title = (self.skill / "references" / (chapter + ".md")).read_text(encoding="utf-8").splitlines()[0]
            self.assertEqual(single.splitlines().count("#" + title), 1)
        original = {p: (self.work / p).read_bytes() for p in (SINGLE, ARCHIVE, WORKFLOW)}
        for path, data in original.items():
            if (ROOT / path).exists():  # ZIP is ignored in a clean checkout.
                self.assertTrue((ROOT / path).read_bytes() == data, f"Stale {path}")
        times = [p.stat().st_mtime_ns for p in (self.single, self.archive)]
        self.build("--check")
        self.assertEqual(times, [p.stat().st_mtime_ns for p in (self.single, self.archive)])
        (self.skill / "SKILL.md").touch()
        self.build()
        for path, data in original.items():
            self.assertEqual((self.work / path).read_bytes(), data)
        self.single.write_bytes(original[SINGLE] + b" ")
        self.build("--check", error=str(SINGLE))
        self.assertEqual(self.single.read_bytes(), original[SINGLE] + b" ")

    def test_manifest_includes_new_files_and_exact_bytes(self):
        (self.skill / "references/extra.md").write_text("# Package extra\n", encoding="utf-8")
        module = self.skill / "scripts/sub/new.py"
        module.parent.mkdir()
        module.write_bytes(b"# helper\n")
        self.build()
        self.assertNotIn("Package extra", self.single.read_text(encoding="utf-8"))
        expected = {p.relative_to(self.skill.parent).as_posix(): p.read_bytes()
                    for p in self.skill.rglob("*") if p.is_file() and p.suffix in {".md", ".py", ".yaml", ".yml"}
                    and not any(s.startswith(".") for s in p.relative_to(self.skill).parts)}
        with ZipFile(self.archive) as z:
            self.assertEqual(z.namelist(), sorted(expected))
            self.assertIsNone(z.testzip())
            for path, data in expected.items():
                self.assertEqual(z.read(path), data)
        module.write_bytes(b"# changed\n")
        self.build("--check", error=str(ARCHIVE))

    def test_portable_workflow(self):
        self.build()
        with ZipFile(self.archive) as portable, ZipFile(self.work / WORKFLOW) as packaged:
            content = {"workflow/.agents/skills/" + k: portable.read(k) for k in portable.namelist()}
            for file in ("AGENTS.md", "tools/release.py"):
                content["workflow/" + file] = (ROOT / file).read_bytes()
            self.assertEqual(packaged.namelist(), sorted(content))
            for key, b in content.items():
                self.assertEqual(packaged.read(key), b)
        entry = self.work / "tools/release.py"
        entry.write_bytes(entry.read_bytes() + b"# new revision")
        self.build("--check", error=str(WORKFLOW))
        entry.unlink()
        self.build(error="Missing or unsafe workflow file")

    def test_bad_archives_are_rejected_without_repair(self):
        self.build()
        good = self.archive.read_bytes()
        with ZipFile(self.archive) as z:
            names = z.namelist()
        for issue in ("missing", "duplicate", "escape", "changed", "corrupt"):
            with self.subTest(issue=issue):
                if issue == "corrupt":
                    self.archive.write_bytes(good[:32])
                elif issue in ("missing", "changed"):
                    with ZipFile(self.archive, "w") as z:
                        if issue == "changed":
                            z.writestr(names[0], b"new")
                        for name in names[1:]:
                            z.writestr(name, (self.skill.parent / name).read_bytes())
                else:
                    self.archive.write_bytes(good)
                    with warnings.catch_warnings(), ZipFile(self.archive, "a") as z:
                        warnings.filterwarnings("ignore", message="Duplicate name:")
                        z.writestr(names[0] if issue == "duplicate" else "../unexpected", b"extra")
                damaged = self.archive.read_bytes()
                self.build("--check", error=str(ARCHIVE))
                self.assertEqual(self.archive.read_bytes(), damaged)
                self.assertFalse((self.work / "unexpected").exists())

    def test_required_files_and_path_guards(self):
        for name in ("SKILL.md", "agents/openai.yaml", "scripts/check_motion.py", "scripts/check_stage.py", "scripts/blind_board.py",
                     "scripts/contour_plan.py", "scripts/check_response.py", "scripts/compare_cameras.py",
                     "references/face-camera.md", "references/contour-pass.md",
                     "scripts/mesh_sections.py", "references/tools.md", "references/gate.md", "references/head-neck.md"):
            with self.subTest(name=name):
                file = self.skill / name
                original = file.read_bytes()
                file.unlink()
                self.build(error="Missing required files")
                file.write_bytes(original)
        (self.skill / "scripts/link.py").symlink_to(self.work / BUILDER)
        self.build(error="Symlink")
        self.assertFalse((self.work / "share").exists())

    def test_broken_links_and_ambiguous_headings(self):
        for filename, extra, error in (
            ("references/tools.md", "[unused](unknown.md)", "Broken link"),
            ("references/gate.md", "[bad](#missing)", "Broken link"),
            ("references/body-motion.md", "[bad](../../outside.md)", "Broken link"),
            ("references/head-neck.md", "[package only](tools.md)", "Package-only"),
            ("references/tools.md", "python3 scripts/unknown.py", "Missing script"),
            ("references/character-fit.md", "## 疊圖\n## 疊圖", "ambiguous heading"),
            ("SKILL.md", "## More methods", "Expected optional tools"),
        ):
            with self.subTest(extra=extra):
                path = self.skill / filename
                original = path.read_bytes()
                path.write_bytes(original + f"\n{extra}\n".encode())
                self.build(error=error)
                path.write_bytes(original)

    def test_real_motion_pairs(self):
        root = ASSETS_ROOT or ROOT
        welcome = root / "a27-uniform/out/Welcome.vrma"
        cases = {"legacy/a8/out/Lyra-Lite.vrm": [], "legacy/a15-drape/out/Shiori-Lite.vrm": [],
                 "a27-uniform/out/Suzune.vrm": ["happy", "oh"], "legacy/a28e-nagi/out/Nagi.vrm": ["happy"]}
        missing = [str(p) for p in (welcome, *(root / f for f in cases)) if not p.is_file()]
        if missing:
            if ASSETS_ROOT:
                self.fail("Missing requested assets: " + ", ".join(missing))
            self.skipTest("Local models unavailable. Supply --assets-root to require the four model pairs")
        self.build()
        with ZipFile(self.archive) as z:
            z.extractall(self.work)
        check = self.work / "vrm-portrait-fit/scripts/check_motion.py"

        def run(code, *files):
            p = subprocess.run([sys.executable, check, *files], cwd=self.work, capture_output=True, text=True)
            self.assertEqual(p.returncode, code, (p.stderr, p.stdout[:200]))
            return json.loads(p.stdout) if code != 2 else None

        for filename, expected in cases.items():
            clip = run(int(bool(expected)), root / filename, welcome)["clips"][0]
            self.assertEqual(sorted(clip["missingExpressions"]), expected)
            self.assertEqual(clip["expressions"]["happy"]["seconds"], 1.4)
            self.assertEqual(clip["expressions"]["oh"]["seconds"], 2.866667)
        run(0, root / "a27-uniform/out/Suzune.vrm", "--require", "lookLeft")
        model = root / "legacy/a28e-nagi/out/Nagi.vrm"
        run(1, model, "--require", "lookLeft")
        run(2, welcome)
        # Mutate only a temporary copy of the real clip.
        b = bytearray(welcome.read_bytes())
        size = struct.unpack_from("<I", b, 12)[0]
        d = json.loads(b[20:20+size])
        node = d["extensions"]["VRMC_vrm_animation"]["expressions"]["preset"]["happy"]["node"]
        anim = d["animations"][0]
        channel = next(c for c in anim["channels"] if c["target"]["node"] == node)
        sampler = anim["samplers"][channel["sampler"]]
        ac = d["accessors"][sampler["output"]]
        view = d["bufferViews"][ac["bufferView"]]
        offset = 28 + size + view.get("byteOffset", 0) + ac.get("byteOffset", 0)
        path = self.work / "weight.vrma"
        for value in (0, .3):
            for j in range(ac["count"]):
                struct.pack_into("<f", b, offset + j * view.get("byteStride", 12), value)
            path.write_bytes(b)
            track = run(int(value > 0), model, path)["clips"][0]["expressions"]["happy"]
            self.assertFalse(track["varying"])
            self.assertEqual(track["status"] == "active", value > 0)
        sampler["interpolation"] = "CUBICSPLINE"
        doc = json.dumps(d).encode()
        doc += b" " * (-len(doc) % 4)
        b[20:20+size] = doc
        struct.pack_into("<II", b, 8, len(b), len(doc))
        path.write_bytes(b)
        run(2, model, path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets-root", type=Path, help="require legacy and a27-uniform exports under this directory")
    args, rest = parser.parse_known_args()
    if args.assets_root:
        ASSETS_ROOT = args.assets_root.resolve()
    unittest.main(argv=[sys.argv[0], *rest])
