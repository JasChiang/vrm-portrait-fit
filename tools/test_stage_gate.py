"""Black-box tests of receipts and real release. All evidence is synthetic and temporary.

These fixtures exercise the fields checked by the tools, not full VRM conformance
or visual approval. No artist files or old characters are required.
"""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from PIL import Image, ImageDraw

TOOLS = Path(__file__).resolve().parent
SCRIPTS = TOOLS.parent / ".agents/skills/vrm-portrait-fit/scripts"
CHECK = SCRIPTS / "check_stage.py"
RELEASE = TOOLS / "release.py"
FILES = dict(vrm="out/mesh.vrm", glb="out/static.glb", vrma="out/clip.vrma",
             video="out/clip.mp4", preview="out/view.html")
MASTER = "art/main.png"
REPORT = "qa/review.txt"
SECTIONS = "qa/sections.json"


def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def binary(doc, arrays):
    """Package small accessors into a real GLB 2 container."""
    data, views, accessors = bytearray(), [], []
    for kind, values in arrays:
        size = {"VEC3": 3, "VEC4": 4, "SCALAR": 1}[kind]
        views.append(dict(buffer=0, byteOffset=len(data), byteLength=4*len(values)))
        data.extend(struct.pack(f"<{len(values)}f", *values))
        accessors.append(dict(bufferView=len(views)-1, componentType=5126,
                              type=kind, count=len(values)//size))
    doc.update(asset={"version": "2.0"}, accessors=accessors, bufferViews=views,
               buffers=[{"byteLength": len(data)}])
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    body = struct.pack("<I4s", len(text), b"JSON") + text
    body += struct.pack("<I4s", len(data), b"BIN\0") + data
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


def model(label, vrm=False, weight=1, position=0):
    primitive = {"attributes": {"POSITION": position}, "targets": [{"POSITION": 1}]}
    doc = dict(meshes=[dict(name="Panel", primitives=[primitive])],
               nodes=[dict(name="hips", children=[1]), dict(mesh=0, name=label)])
    if vrm:
        bind = dict(node=1, index=0, weight=weight)
        blink = {"morphTargetBinds": [bind]}
        ext = dict(specVersion="1.0", humanoid={"humanBones": {"hips": {"node": 0}}},
                   expressions={"preset": {"blink": blink}})
        doc["extensions"] = {"VRMC_vrm": ext}
    return binary(doc, [("VEC3", [-1, 0, 0, 1, 0, 0, 0, 2, 1]),
                        ("VEC3", [0, 0, 0, 0, 0, 0, 0, -.1, 0])])


def motion(blink=(0, 1), bone=True, final=(0, .6, 0, .8), broken_output=False):
    ext = dict(specVersion="1.0", humanoid={"humanBones": {"hips": {"node": 0}}},
               expressions={"preset": {"blink": {"node": 1}}})
    arrays = [("SCALAR", [0, 4])]
    samplers, channels = [], []

    def track(node, path, kind, values):
        channels.append({"target": {"node": node, "path": path}, "sampler": len(samplers)})
        samplers.append(dict(input=0, output=len(arrays)))
        arrays.append((kind, values))

    if bone:
        track(0, "rotation", "VEC4", [0, 0, 0, 1, *final])
        if broken_output:
            samplers[0]["output"] = 1234
    if blink is not None:
        track(1, "translation", "VEC3", [blink[0], 0, 0, blink[1], 0, 0])
    anim = dict(channels=channels, samplers=samplers)
    return binary(dict(nodes=[{}, {}], extensions={"VRMC_vrm_animation": ext}, animations=[anim]), arrays)


def fixture(root):
    for folder in ("art", "out", "src"):
        (root / folder).mkdir()
    (root / "src/build.py").write_text('# Stand-in source for release tests\nprint("synthetic")\n')
    (root / "private.txt").write_text("must stay outside the release")
    (root / FILES["vrm"]).write_bytes(model("animated", vrm=True))
    (root / FILES["glb"]).write_bytes(model("static"))
    (root / FILES["vrma"]).write_bytes(motion())
    (root / "out/player.js").write_text("document.title='synthetic test'")
    (root / FILES["preview"]).write_text('<html><body><script src="player.js"></script></body></html>')
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=320x180:rate=12:duration=5", "-c:v", "mpeg4", "-q:v", "6",
                    FILES["video"]], cwd=root, check=True)
    for n in range(2, 7):
        (root / f"art/step-{n}.glb").write_bytes(model(f"stage-{n}"))
    result = subprocess.run([sys.executable, "-B", str(SCRIPTS / "mesh_sections.py"),
                             "art/step-2.glb", "--mesh", "Panel", "--height", "0.5", "1.5"],
                            cwd=root, capture_output=True, text=True, check=True)
    (root / SECTIONS).write_text(result.stdout)


def repair(root, n, record):
    old = f"art/previous-{n}.png"
    picture = Image.new("RGB", (144, 144), "white")
    ImageDraw.Draw(picture).polygon([(15, 120), (100, 130), (48, 16)], fill="navy")
    picture.save(root / old)
    return dict(issue="正面圖塊的三角形頂角過高", change="將頂點下移兩個像素再重繪",
                recheck="正面重新看頂角不再蓋住上緣", protected="側面底邊位置維持在原來高度",
                view="front", source=record["visual"]["source"], before=dict(file=old),
                after=record["images"][record["visual"]["image"]])


def fill(root, n, candidate):
    """Populate the actual CLI template. Distinct roles share disjoint image crops."""
    path = root / f"qa/{n}.json"
    record = json.loads(path.read_text())
    record["decision"] = "pass"
    for key in record["observations"]:
        record["observations"][key] = f"合成測試第 {n} 關的 {key} 圖塊含可辨識的三角形記號"
    roles = record["images"]
    if roles:
        side = 144
        sheet = Image.new("RGB", (side*len(roles), side), "white")
        draw = ImageDraw.Draw(sheet)
        for i, (name, item) in enumerate(roles.items()):
            x = side*i
            draw.polygon([(x+7, 121), (x+100, 133-i), (x+42+i*5, 8+n)],
                         fill=(n*28, i*13, 130), outline="black")
            draw.text((x+5, 5), f"{n} / {name}", fill="black")
            box = [x, 0, x+side, side]
            if n == 1 and name == "main":
                item["file"] = MASTER
                sheet.crop(box).save(root / MASTER)
            else:
                item.update(file=f"art/sheet-{n}.png", box=box)
                if n == 1 and "levels" in item:
                    item["levels"]["top"] = 9
                    if not name.endswith("Back"):
                        item["levels"].update(eye=42, chin=66)
                    if name.startswith("body"):
                        item["levels"].update(shoulder=72, waist=81, hip=94, knee=110, ankle=125, sole=132)
                elif n == 1:
                    item["master"] = MASTER
        sheet.save(root / f"art/sheet-{n}.png")
    if n == 1:
        record.update(maker="fixture-author", origin="自動測試繪製的幾何圖案例，使用同一組座標",
                      motion=dict(bound=["blink"], active=["blink"], changing=["blink"]))
    if 2 <= n <= 6:
        record.update(model=f"art/step-{n}.glb")
        for i, control in enumerate(record["controls"]):
            view = control.get("view") or "front"
            control.update(view=view, source={2: "bare", 3: "features", 4: "hair",
                                              5: "body", 6: "outfit"}[n],
                           reading=f"{20+n+i} px", target=f"Panel vertex {n} {view}",
                           result=f"第 {n} 關的 {view} 投影頂點落在底邊中點上方 {20+n+i} px")
    if n == 2:
        record.update(sections=SECTIONS, cameras={
            "left": dict(yaw=-36, pitch=1, scale=1, dx=0, dy=3, basis="左側以三角底邊與中心線估算角度"),
            "right": dict(yaw=42, pitch=-1, scale=1.2, dx=3, dy=0, basis="右側以頂角與斜邊長度估算偏轉")})
    if 2 <= n <= 7:
        record["visual"].update(source="main" if n == 7 else record["controls"][0]["source"],
                                view="front", expected="參考圖三角頂端在底邊左半部上方",
                                seen="正面三角形偏左，右側斜邊較長", decision="pass")
    if n == 3:
        record["repairs"] = [repair(root, n, record)]
    if n == 7:
        record.update(files=FILES, source="src/build.py", extra=["out/player.js"], code="A")
    if n == 8:
        record.update(candidate=candidate, reviewer="fixture-reviewer", report=REPORT)
        record["windows"] = {
            "turn": dict(start=0.15, end=1.8, finding="畫面左側色塊移動時圖案保持清楚"),
            "gesture": dict(start=2.2, end=4.5, finding="後半部的色條移動後仍可分辨邊緣")}
        lines = [record["reviewer"], candidate, "blind: A", "eyes: pass", "hair: pass", "likeness: pass",
                 "motion: pass", "playback: pass", "decision: pass", *record["observations"].values(),
                 *(w["finding"] for w in record["windows"].values())]
        (root / REPORT).write_text("\n".join(lines), encoding="utf-8")
    dump(path, record)


def cli(script, root, *args, reject=False):
    command = [sys.executable, "-B", str(script), str(root), *map(str, args)]
    p = subprocess.run(command, cwd=root.parent, capture_output=True, text=True, timeout=60)
    if (p.returncode == 0) == reject:
        raise AssertionError(f"{script.name} {args} exit {p.returncode}\n{p.stdout}\n{p.stderr}")
    if not reject and args[0] in ("--prepare", "--check"):
        digest = p.stdout.strip().splitlines()[-1]
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise AssertionError(f"Expected final SHA-256 output: {p.stdout!r}")
        return digest


@contextmanager
def replaced(path, data):
    old = path.read_bytes()
    path.write_bytes(data)
    try:
        yield
    finally:
        path.write_bytes(old)


class StageGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = Path(tmp.name).resolve()
        cls.seed = cls.base / "seed"
        cls.seed.mkdir()
        cli(CHECK, cls.seed, "--init")
        fixture(cls.seed)
        cls.digests = {}
        # Keep snapshots just BEFORE each stage. Each failure case edits one
        # otherwise passing input, without relying on a stale seal to reject it.
        for n in range(1, 9):
            fill(cls.seed, n, cls.digests.get(7))
            shutil.copytree(cls.seed / "qa", cls.base / str(n))
            digest = cli(CHECK, cls.seed, "--prepare", n)
            cli(CHECK, cls.seed, "--seal", n, digest)
            if digest != cli(CHECK, cls.seed, "--check", n):
                raise AssertionError(f"Stage {n} digest changed after sealing")
            cls.digests[n] = digest

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=self.base)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "work"
        self.zip = self.root.parent / "release.zip"
        shutil.copytree(self.seed, self.root)

    def draft(self, n):
        qa = self.root / "qa"
        shutil.rmtree(qa)
        shutil.copytree(self.base / str(n), qa)
        self.assertEqual(cli(CHECK, self.root, "--prepare", n), self.digests[n])
        return json.loads((qa / f"{n}.json").read_text())

    def reject_edits(self, n, record, edits):
        path = self.root / f"qa/{n}.json"
        for name, edit in edits.items():
            with self.subTest(change=name):
                changed = deepcopy(record)
                edit(changed)
                with replaced(path, json.dumps(changed, ensure_ascii=False, indent=2).encode()):
                    cli(CHECK, self.root, "--prepare", n, reject=True)

    def blocked(self):
        cli(CHECK, self.root, "--check", 8, reject=True)
        cli(RELEASE, self.root, "--output", self.zip, reject=True)
        self.assertFalse(self.zip.exists())

    def test_eight_stages_release_and_recheck_extracted_package(self):
        self.assertEqual(len(set(self.digests.values())), 8)
        cli(RELEASE, self.root, "--output", self.zip)
        with ZipFile(self.zip) as z:
            self.assertIsNone(z.testzip())
            self.assertNotIn("private.txt", z.namelist())
            for file in [*FILES.values(), MASTER, REPORT, SECTIONS, "src/build.py", "out/player.js", "qa/8.json"]:
                self.assertEqual(z.read(file), (self.root / file).read_bytes())
            extracted = self.root.parent / "extracted"
            z.extractall(extracted)
        self.assertEqual(cli(CHECK, extracted, "--check", 8), self.digests[8])

    def test_init_preserves_work_and_forged_receipt_blocks_delivery(self):
        cli(CHECK, self.root, "--init")
        self.assertEqual(cli(CHECK, self.root, "--check", 8), self.digests[8])
        path = self.root / "qa/1.receipt.json"
        receipt = json.loads(path.read_text())
        receipt["digest"] = "0" * 64
        dump(path, receipt)
        self.blocked()

    def test_reseal_needs_fresh_review_on_affected_branch(self):
        (self.root / "art/step-4.glb").write_bytes(model("new hair snapshot"))
        cli(CHECK, self.root, "--prepare", 4, reject=True)
        path = self.root / "qa/4.json"
        record = json.loads(path.read_text())
        record["observations"]["holdout"] += "，換版後再查側面三角頂點"
        dump(path, record)
        cli(CHECK, self.root, "--prepare", 4, reject=True)
        record["repairs"].append(repair(self.root, 4, record))
        dump(path, record)
        digest = cli(CHECK, self.root, "--prepare", 4)
        self.assertNotEqual(digest, self.digests[4])
        cli(CHECK, self.root, "--seal", 4, digest)
        self.assertEqual(cli(CHECK, self.root, "--check", 6), self.digests[6])
        cli(CHECK, self.root, "--prepare", 7, reject=True)
        self.blocked()

    def test_cannot_skip_seal_or_required_parent(self):
        self.draft(1)
        for n in (1, 2, 5, 7, 8):
            cli(CHECK, self.root, "--check", n, reject=True)
        cli(CHECK, self.root, "--seal", 1, "0"*64, reject=True)
        # Supply valid downstream records but omit the upstream seals.
        for n in range(2, 9):
            shutil.copyfile(self.seed / f"qa/{n}.json", self.root / f"qa/{n}.json")
        cli(CHECK, self.root, "--prepare", 2, reject=True)
        cli(CHECK, self.root, "--prepare", 5, reject=True)
        cli(CHECK, self.root, "--seal", 1, self.digests[1])
        for n in (5, 6):
            digest = cli(CHECK, self.root, "--prepare", n)
            cli(CHECK, self.root, "--seal", n, digest)
        cli(CHECK, self.root, "--prepare", 7, reject=True)
        self.blocked()

    def test_cannot_publish_before_review_or_without_body(self):
        self.draft(8)
        self.blocked()
        self.draft(6)
        shutil.copyfile(self.seed / "qa/7.json", self.root / "qa/7.json")
        cli(CHECK, self.root, "--prepare", 7, reject=True)

    def test_decision_source_and_evidence(self):
        rec = self.draft(1)
        self.reject_edits(1, rec, {
            "pending": lambda d: d.update(decision="pending"),
            "revision": lambda d: d.update(decision="revise"),
            "blocker": lambda d: d.update(blockers=["需要重畫"]),
            "generic": lambda d: d["observations"].update(views="正常"),
            "repeated": lambda d: d["observations"].update(views=d["observations"]["identity"]),
            "no original": lambda d: d["images"].pop("main"),
            "accessories only": lambda d: d["observations"].pop("eyes"),
            "different master": lambda d: d["images"]["body"].update(master="art/sheet-1.png"),
            "same box": lambda d: d["images"].update(body=d["images"]["head"]),
            "outside": lambda d: d["images"]["body"].update(box=[0, 0, 15000, 15000]),
            "no file": lambda d: d["images"]["head"].update(file="art/missing.png"),
            "escape": lambda d: d.update(extra=["../work/private.txt"]),
        })
        with Image.open(self.root / MASTER) as image:
            image.save(self.root / "art/copy.png", compress_level=0)
        self.assertNotEqual((self.root / MASTER).read_bytes(), (self.root / "art/copy.png").read_bytes())
        self.reject_edits(1, rec, {
            "reencoded copy": lambda d: d["images"].update(body=dict(file="art/copy.png", master=MASTER))})
        for color in ("white", (0, 20, 30, 0)):
            blank = self.root / "art/blank.png"
            Image.new("RGBA", (144, 144), color).save(blank)
            with self.subTest(color=color), replaced(self.root / MASTER, blank.read_bytes()):
                cli(CHECK, self.root, "--prepare", 1, reject=True)
        with replaced(self.root / MASTER, b"fake png"):
            cli(CHECK, self.root, "--prepare", 1, reject=True)

    def test_missing_views_and_layer_evidence(self):
        rec = self.draft(1)
        self.reject_edits(1, rec, {
            "missing side": lambda d: d["images"].pop("bodyRight"),
            "outside crop": lambda d: d["images"]["headFront"]["levels"].update(eye=145),
            "no height": lambda d: d["images"]["bodyLeft"]["levels"].update(sole=None),
            "flipped levels": lambda d: d["images"]["headLeft"]["levels"].update(chin=15),
        })
        for n, keys in [(2, ["meshCross"]), (3, ["featureParts"]),
                        (4, ["faceDiffFront", "faceDiffLeft", "faceDiffRight", "occlusionLeft", "occlusionRight"]),
                        (5, ["jointProjection"]), (6, ["paletteDiff"]), (7, ["contact"])]:
            rec = self.draft(n)
            self.reject_edits(n, rec, {key: lambda d, k=key: d["images"].pop(k) for key in keys})
            self.reject_edits(n, rec, {
                "diagnostic as clean": lambda d: d["visual"].update(image=keys[0]),
                "annotation as master": lambda d: d["visual"].update(source="headLeft"),
            })

    def test_head_controls_and_section_geometry(self):
        rec = self.draft(2)
        self.reject_edits(2, rec, {
            "earlier pixels": lambda d: d["images"].update(front=dict(file=MASTER)),
            "same sign": lambda d: d["cameras"]["left"].update(yaw=35),
            "no basis": lambda d: d["cameras"]["right"].update(basis=""),
            "nonpositive scale": lambda d: d["cameras"]["left"].update(scale=0),
            "duplicate view": lambda d: d["controls"][0].update(view="side"),
            "unlinked source": lambda d: d["controls"][0].update(source="missing"),
            "no unit": lambda d: d["controls"][1].update(reading="65"),
            "no target": lambda d: d["controls"][0].update(target=""),
            "no independent observation": lambda d: d["observations"].pop("holdout"),
            "other mesh": lambda d: d.update(model="art/step-3.glb"),
        })
        path = self.root / SECTIONS
        for edit in ("same height", "invented segment", "one slice"):
            with self.subTest(change=edit):
                changed = json.loads(path.read_text())
                cuts = changed["sections"]
                if edit == "same height":
                    cuts[1] = cuts[0]
                elif edit == "invented segment":
                    cuts[0]["segments"][0]["xz"][0][0] += 1
                else:
                    cuts.pop()
                with replaced(path, json.dumps(changed).encode()):
                    cli(CHECK, self.root, "--prepare", 2, reject=True)

    def test_partial_repair_or_stale_seal(self):
        rec = self.draft(3)
        self.reject_edits(3, rec, {
            "no protected recheck": lambda d: d["repairs"][0].pop("protected"),
            "no repair": lambda d: d["repairs"][0].update(change=""),
            "missing previous image": lambda d: d["repairs"][0].pop("before"),
            "same render twice": lambda d: d["repairs"][0].update(before=d["repairs"][0]["after"]),
            "unlinked art": lambda d: d["repairs"][0].update(source="missing"),
            "no comparison angle": lambda d: d["repairs"][0].update(view=""),
        })
        rec["observations"]["eyes"] += "，修改後再次核對頂點"
        dump(self.root / "qa/3.json", rec)
        cli(CHECK, self.root, "--seal", 3, self.digests[3], reject=True)
        self.assertNotEqual(cli(CHECK, self.root, "--prepare", 3), self.digests[3])

    def test_first_pass_needs_the_art_and_clean_render_but_no_fake_repair(self):
        rec = self.draft(4)
        self.assertEqual(rec["repairs"], [])
        self.reject_edits(4, rec, {
            "no comparison": lambda d: d.pop("visual"),
            "unlinked reference": lambda d: d["visual"].update(source="other"),
            "wireframe only": lambda d: d["visual"].update(image="overlay"),
            "no angle": lambda d: d["visual"].update(view=""),
            "no first impression": lambda d: d["visual"].update(seen=""),
            "repeat design": lambda d: d["visual"].update(seen=d["visual"]["expected"]),
            "weak likeness": lambda d: d["visual"].update(decision="revise"),
        })
        cli(CHECK, self.root, "--seal", 4, self.digests[4])

    def test_single_candidate_can_reach_release_without_any_repairs(self):
        self.draft(3)
        for n in range(3, 9):
            path = self.root / f"qa/{n}.json"
            if n > 3:
                fill(self.root, n, candidate)
            record = json.loads(path.read_text())
            record["repairs"] = []
            dump(path, record)
            candidate = cli(CHECK, self.root, "--prepare", n)
            cli(CHECK, self.root, "--seal", n, candidate)
        cli(RELEASE, self.root, "--output", self.zip)
        with ZipFile(self.zip) as bundle:
            self.assertNotIn("art/previous-3.png", bundle.namelist())
            for n in range(1, 9):
                self.assertEqual(json.loads(bundle.read(f"qa/{n}.json"))["repairs"], [])

    def test_blind_code_is_frozen_even_when_current_is_second(self):
        rec = self.draft(7)
        rec["code"] = "B"
        dump(self.root / "qa/7.json", rec)
        candidate = cli(CHECK, self.root, "--prepare", 7)
        self.assertNotEqual(candidate, self.digests[7])
        cli(CHECK, self.root, "--seal", 7, candidate)
        fill(self.root, 8, candidate)
        cli(CHECK, self.root, "--prepare", 8, reject=True)
        report = self.root / REPORT
        report.write_text(report.read_text().replace("blind: A", "blind: B"))
        digest = cli(CHECK, self.root, "--prepare", 8)
        cli(CHECK, self.root, "--seal", 8, digest)
        self.assertEqual(cli(CHECK, self.root, "--check", 8), digest)

    def test_actual_motion_and_deliverables(self):
        rec = self.draft(7)
        self.reject_edits(7, rec, {
            "no source": lambda d: d.update(source=""),
            "unpacked script": lambda d: d.update(extra=[]),
            "no blind code": lambda d: d.update(code=""),
            "no exported portrait": lambda d: d["images"].pop("portrait"),
            "no exported hair": lambda d: d["images"].pop("hairTurn"),
        })
        for name, role, content in [
            ("missing channel", "vrma", motion(None)), ("no bone track", "vrma", motion(bone=False)),
            ("static bone", "vrma", motion(final=(0, 0, 0, 1))),
            ("same orientation", "vrma", motion(final=(0, 0, 0, -1))),
            ("invalid rotation", "vrma", motion(final=(0, 0, 1, 1))),
            ("missing bone output", "vrma", motion(broken_output=True)),
            ("zero", "vrma", motion((0, 0))), ("unchanging", "vrma", motion((.4, .4))),
            ("unbound", "vrm", model("animated", vrm=True, weight=0)),
            ("invalid POSITION", "glb", model("bad", position=1234)),
            ("no geometry", "glb", binary({"meshes": []}, [])),
            ("missing script", "preview", b"<html></html>"),
            ("missing dependency", "preview", b'<html><script src="missing.js"></script></html>'),
            ("remote dependency", "preview", b'<html><script src="https://example.invalid/a.js"></script></html>'),
            ("unreadable", "video", b"fake MP4")]:
            with self.subTest(change=name), replaced(self.root / FILES[role], content):
                cli(CHECK, self.root, "--prepare", 7, reject=True)

    def test_blind_rejection_overrides_global_pass_and_playback(self):
        rec = self.draft(8)
        path = self.root / REPORT
        report = path.read_text()
        for key in ("eyes", "hair", "likeness", "motion", "playback"):
            for replacement in ("", key + ": revise", key + ": pass\n" + key + ": revise"):
                with self.subTest(key=key, replacement=replacement), replaced(
                        path, report.replace(key + ": pass", replacement).encode()):
                    cli(CHECK, self.root, "--prepare", 8, reject=True)
        for verdict in ("blind: none", "blind: B", "", "blind: A\nblind: B"):
            with self.subTest(verdict=verdict), replaced(path, report.replace("blind: A", verdict).encode()):
                cli(CHECK, self.root, "--prepare", 8, reject=True)
        self.reject_edits(8, rec, {
            "invented eye verdict": lambda d: d["observations"].update(eyes="作者自行添加的目視通過結論"),
            "no hair judgement": lambda d: d["observations"].pop("hair"),
        })

    def test_reviewer_candidate_timestamps_and_report_quotes(self):
        rec = self.draft(8)
        shutil.copyfile(self.root / REPORT, self.root / "qa/report.log")
        self.reject_edits(8, rec, {
            "wrong report type": lambda d: d.update(report="qa/report.log"),
            "form as report": lambda d: d.update(report="qa/8.json"),
            "wrong candidate": lambda d: d.update(candidate="f"*64),
            "outside clip": lambda d: d["windows"]["gesture"].update(end=1234),
            "reversed window": lambda d: d["windows"]["turn"].update(start=1.9),
            "invented quote": lambda d: d["windows"]["turn"].update(finding="這是報告中不存在的一段文字"),
        })
        path = self.root / REPORT
        report = path.read_text()
        for verdict in ("decision: revise", "decision: pass\ndecision: revise",
                        "decision: pass\ndecision: pass", "unconfirmed decision: pass"):
            with self.subTest(decision=verdict), replaced(path, report.replace("decision: pass", verdict).encode()):
                cli(CHECK, self.root, "--prepare", 8, reject=True)
        for missing in ("decision: pass", rec["reviewer"], rec["candidate"], rec["windows"]["gesture"]["finding"]):
            with self.subTest(missing=missing), replaced(path, report.replace(missing, "").encode()):
                cli(CHECK, self.root, "--prepare", 8, reject=True)
        with replaced(path, report.replace(rec["reviewer"], "fixture-author").encode()):
            self.reject_edits(8, rec, {"self-review": lambda d: d.update(reviewer="fixture-author")})

    def test_replacements_invalidate_seal_and_publication(self):
        changed = json.loads((self.root / "qa/2.json").read_text())
        changed["observations"]["jaw"] += "，其後變更觀察文字"
        for name, content in [(MASTER, (self.root / "art/sheet-2.png").read_bytes()),
                              (FILES["glb"], model("replacement")),
                              (FILES["vrma"], motion((.2, .9))),
                              ("src/build.py", b"print('changed')"),
                              ("qa/2.json", json.dumps(changed).encode()),
                              (REPORT, (self.root / REPORT).read_bytes() + b"\nAddendum")]:
            with self.subTest(change=name), replaced(self.root / name, content):
                self.blocked()
        self.assertEqual(cli(CHECK, self.root, "--check", 8), self.digests[8])


if __name__ == "__main__":
    unittest.main()
