"""Validate one full-body VRM workflow. A receipt binds evidence, not artistic quality."""
import argparse
import hashlib
from html.parser import HTMLParser
import posixpath
from urllib.parse import unquote, urlsplit
import json
import math
from pathlib import Path
import re
import struct
import subprocess
import sys

import check_motion
import mesh_sections

PARENTS = {1: (), 2: (1,), 3: (2,), 4: (3,), 5: (1,), 6: (5,), 7: (4, 6), 8: (7,)}
CALIBRATION = {
    part + view: ("top", "eye", "chin") + (("shoulder", "waist", "hip", "knee", "ankle", "sole")
                                           if part == "body" else ())
    for part in ("head", "body") for view in ("Front", "Left", "Right", "Back")
}
DIAGNOSTICS = {
    1: tuple(CALIBRATION),
    2: ("meshCross",),
    3: ("featureParts",),
    4: ("faceDiffFront", "faceDiffLeft", "faceDiffRight", "occlusionLeft", "occlusionRight"),
    5: ("jointProjection",),
    6: ("paletteDiff",),
    7: ("contact",),
}
ROLES = {
    1: "main body head bare features hair outfit handsFeet palette",
    2: "front left right side backUnder grey sectionPlot",
    3: "eyesVariant blink gaze mouth",
    4: "layers leftGap rightGap nape",
    5: "front side back handsFeet",
    6: "cut layers light gesture",
    7: "combined player portrait hairTurn",
    8: "",
}
OBS = {
    1: "identity eyes hair silhouette views conflicts motionPlan",
    2: "jaw ears nape holdout",
    3: "eyes expression holdout",
    4: "negativeSpace silhouette holdout",
    5: "proportion thickness balance holdout",
    6: "tailoring surface overlaps holdout",
    7: "playback timing physics intersections offline",
    8: "identity eyes hair closeup deliveryScale weakest",
}
OUTPUTS = {"vrm": ".vrm", "glb": ".glb", "vrma": ".vrma", "video": ".mp4", "preview": ".html"}
REPAIR = ("issue", "change", "recheck", "protected")
VERDICTS = ("eyes", "hair", "likeness", "motion", "playback", "decision")


def template(n):
    roles = ROLES[n].split()
    d = dict(decision="pending", blockers=[], repairs=[], extra=[],
             observations=dict.fromkeys(OBS[n].split(), ""))
    if 2 <= n <= 6:
        roles += (["clean"] if "front" not in roles else []) + ["trace", "overlay"]
        views = ["front", "side", "left", "right"] if n == 2 else [""]
        d.update(model="", controls=[dict(view=v, source="", reading="", target="", result="") for v in views])
    if 2 <= n <= 7:
        clean = "combined" if n == 7 else "front" if "front" in roles else "clean"
        d["visual"] = dict(source="", image=clean, view="", expected="", seen="", decision="pending")
    d["images"] = {k: {"file": ""} for k in roles}
    for role in DIAGNOSTICS.get(n, ()):
        d["images"][role] = {"file": ""}
        if n == 1:
            d["images"][role]["levels"] = dict.fromkeys(CALIBRATION[role])
    if n == 1:
        d.update(maker="", origin="", motion=dict(bound=[], active=[], changing=[]))
        for k in roles[1:]:
            d["images"][k]["master"] = ""
    if n == 2:
        d.update(sections="", cameras={k: dict(yaw=None, pitch=None, scale=None, dx=None, dy=None,
                                               basis="") for k in ("left", "right")})
    if n == 7:
        d.update(files=dict.fromkeys(OUTPUTS, ""), source="", code="")
    if n == 8:
        d.update(reviewer="", candidate="", report="", windows={
            k: dict(start=None, end=None, finding="") for k in ("turn", "gesture")})
    return d


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique_keys(items):
    data = {}
    for key, value in items:
        require(key not in data, f"duplicate field {key}")
        data[key] = value
    return data


def read_json(path):
    return json.loads(path.read_text("utf-8"), object_pairs_hook=unique_keys)


def canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024*1024), b""):
            h.update(block)
    return h.hexdigest()


def filename(root, name):
    require(isinstance(name, str) and name and not any(c in name for c in "\\:\0")
            and all(p and not p.endswith((" ", ".")) and p not in (".", "..") for p in name.split("/")),
            f"need a safe relative file name, got {name!r}")
    path = root / name
    require(path.resolve() == path and path.is_relative_to(root), f"no links or escapes: {name}")
    return path


def number(v):
    return type(v) in (int, float) and math.isfinite(v)


def detail(s, label, length=8):
    require(isinstance(s, str), f"{label}: expected text")
    text = re.sub(r"[\W_]", "", s).casefold()
    require(len(text) >= length and (length < 5 or len(set(text)) >= 4)
            and text not in {"pass", "ok", "notapplicable", "todo", "pending", "placeholder", "untested"},
            f"{label}: give a concrete observation, not a placeholder")
    return text


def prose(d, names):
    require(isinstance(d, dict) and d.keys() == set(names), f"need fields {names}")
    seen = [detail(d[key], key) for key in names]
    require(len(seen) == len(set(seen)), "repeated observations")


def check_images(n, images, get):
    from PIL import Image
    if n is not None:
        require(images.keys() == template(n)["images"].keys(), f"need images for {list(template(n)['images'])}")
    crops, pixels = {}, set()
    for role, ref in images.items():
        path = get(ref["file"])
        if n == 1 and role != "main" and role not in CALIBRATION:
            require(ref["master"] == images["main"]["file"] and ref["file"] != ref["master"],
                    f"{role}: expected a supplement referencing this master")
        with Image.open(path) as im:
            require(im.format in ("PNG", "JPEG", "WEBP"), f"{role}: unsupported image format")
            box = ref.get("box", [0, 0, im.width, im.height])
            x, y, w, h = box
            require(all(type(k) is int for k in box) and 0 <= x < w <= im.width and 0 <= y < h <= im.height,
                    f"{role}: invalid image region")
            if n == 1 and role in CALIBRATION:
                levels = ref["levels"]
                require(levels.keys() == set(CALIBRATION[role]), f"{role}: missing calibration levels")
                require(all(v is None or (number(v) and 0 <= v < h-y) for v in levels.values()),
                        f"{role}: expected crop-relative height or null")
                bottom = "sole" if role.startswith("body") else "chin"
                require(number(levels["top"]) and (role == "headBack" or number(levels[bottom])),
                        f"{role}: need visible limits")
                if levels[bottom] is not None:
                    require(levels["top"] < levels[bottom], f"{role}: reversed limits")
                if levels["eye"] is not None:
                    require(levels["top"] < levels["eye"] and
                            (levels["chin"] is None or levels["eye"] < levels["chin"]),
                            f"{role}: invalid eye height")
            for a, b, c, d in crops.setdefault(path, []):
                require(w <= a or h <= b or x >= c or y >= d, f"{role}: overlapping regions in {path.name}")
            crops[path].append(box)
            with im.crop(box).convert("RGBA") as region:
                lo, hi = region.getchannel("A").getextrema()
                require(hi and any(a != b for a, b in region.getextrema()), f"{role}: blank image")
                key = region.size, hashlib.sha256(region.tobytes()).digest()
                require(key not in pixels, f"{role}: duplicate image pixels")
                pixels.add(key)
    return pixels


def check_visual(n, d, design, get):
    """Link the first visual judgement to the art and an actual clean view."""
    visual = d["visual"]
    require(visual.keys() == template(n)["visual"].keys(), "incomplete visual comparison")
    require(visual["decision"] == "pass", "visual comparison pending or needs revision")
    require(visual["source"] in ROLES[1].split(), "identify the stage 1 reference image")
    require(visual["image"] in d["images"] and visual["image"] not in DIAGNOSTICS.get(n, ())
            and visual["image"] not in {"trace", "overlay", "sectionPlot"},
            "identify the clean model view")
    detail(visual["view"], "view", 1)
    prose({k: visual[k] for k in ("expected", "seen")}, ("expected", "seen"))
    for item in d["repairs"]:
        require(item.keys() == {*REPAIR, "before", "after", "source", "view"},
                "a repair needs the reference, view and both renders")
        prose({k: item[k] for k in REPAIR}, REPAIR)
        require(item["source"] in ROLES[1].split(), "identify the repair reference")
        detail(item["view"], "repair view", 1)
        # The final after view may also serve as a regular stage image.
        # Compare only within this pair, allowing reuse between consecutive rounds.
        check_images(None, {k: item[k] for k in ("before", "after")}, get)


def geometry(path):
    require(path.suffix.lower() in (".glb", ".vrm"), "expected a GLB or VRM snapshot")
    doc, blob = mesh_sections.glb(path.read_bytes())
    require(doc["meshes"], "no geometry")
    for mesh in doc["meshes"]:
        # Trigger actual index and POSITION reads for every primitive.
        for _ in mesh_sections.triangles(doc, blob, mesh):
            pass


def check_shape(n, d, get):
    path = get(d["model"])
    geometry(path)
    require(isinstance(d["controls"], list) and d["controls"], "no design controls")
    for ctl in d["controls"]:
        require(ctl["source"] in ROLES[1].split(), "control source must match stage 1 image role")
        detail(ctl["view"], "view", 1)
        detail(ctl["target"], "target", 1)
        require(re.search(r"\d", ctl["reading"]) and re.search(r"[^\W\d_]|[%°]", ctl["reading"]),
                "reading must include a number and unit")
        detail(ctl["result"], "result")
    if n != 2:
        return
    require({"front", "side", "left", "right"} <= {c["view"] for c in d["controls"]},
            "show how front, side and each oblique view constrained the surface")
    left, right = d["cameras"]["left"], d["cameras"]["right"]
    for camera in (left, right):
        require(all(number(camera[k]) for k in ("yaw", "pitch", "scale", "dx", "dy"))
                and camera["scale"] > 0 and 0 < abs(camera["yaw"]) < 90 and abs(camera["pitch"]) < 90,
                "invalid oblique camera")
        detail(camera["basis"], "calibration basis")
    require(left["yaw"] * right["yaw"] < 0 and left["basis"].strip() != right["basis"].strip(),
            "provide separate oblique registrations")
    cuts = read_json(get(d["sections"]))
    heights = [s["height"] for s in cuts["sections"]]
    require(all(number(y) for y in heights) and len(set(heights)) >= 2,
            "need distinct section heights")
    expected = mesh_sections.report(path.read_bytes(), None, cuts["meshIndex"], heights)
    require(canonical(expected) == canonical(cuts) and all(not s["issues"] for s in expected["sections"]),
            "invalid sections or inconsistent with this mesh")


def movie_duration(path):
    # Read the video stream rather than an audio track or container duration.
    args = ["-v", "error", "-protocol_whitelist", "file", "-f", "mov"]
    probe = subprocess.run(["ffprobe", *args, "-select_streams", "v:0", "-show_entries",
                            "stream=duration,width,height,nb_frames", "-of", "json", str(path)],
                           capture_output=True, check=True, timeout=90)
    v = json.loads(probe.stdout)["streams"][0]
    duration = float(v["duration"])
    require(number(duration) and duration > 0 and int(v["nb_frames"]) >= 2 and v["width"] and v["height"],
            "missing video or invalid duration")
    subprocess.run(["ffmpeg", "-nostdin", "-xerror", *args, "-i", str(path),
                    "-map", "0:v:0", "-f", "null", "-"], check=True, timeout=300)
    return duration


def verify_bones(path, bones):
    doc, ext, buf = check_motion.glb(path, "VRMC_vrm_animation")
    mapped = {v["node"] for k, v in ext["humanoid"]["humanBones"].items() if k in bones}
    for anim in doc["animations"]:
        moved = False
        for c in anim["channels"]:
            target = c["target"]
            if target.get("node") not in mapped or target["path"] not in ("rotation", "translation"):
                continue
            samp = check_motion.at(anim["samplers"], c["sampler"])
            require(samp.get("interpolation", "LINEAR") in ("LINEAR", "STEP"), "unsupported bone interpolation")
            times = check_motion.values(doc, buf, samp["input"], "SCALAR")
            rot = target["path"] == "rotation"
            values = check_motion.values(doc, buf, samp["output"], "VEC4" if rot else "VEC3", vectors=True)
            require(times[0] >= 0 and len(times) == len(values) and all(a < b for a, b in zip(times, times[1:])),
                    "invalid bone keys")
            if rot:
                require(all(abs(math.hypot(*v)-1) < 0.001 for v in values), "non-unit rotation")
            # q and -q encode the same orientation.
            for key in values[1:]:
                if math.dist(values[0], key) > 1e-6 and (not rot or math.dist(values[0], [-x for x in key]) > 1e-6):
                    moved = True
        require(moved, "no changing mapped humanoid track")


class Preview(HTMLParser):
    """Check visible static dependencies. JS-built URLs still need offline replay."""
    def __init__(self, preview, allowed):
        super().__init__()
        self.base = posixpath.dirname(preview)
        self.allowed = allowed
        self.in_script = self.executable = False

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        require(tag != "base", "offline preview must use paths relative to its HTML")
        if tag == "script":
            self.in_script = fields.get("type", "").lower() in ("", "text/javascript", "application/javascript", "module")
        attr = "href" if tag == "link" else "src"
        if tag not in ("img", "script", "link", "audio", "video", "source", "iframe") or attr not in fields:
            return
        uri = urlsplit(fields[attr] or "")
        if uri.scheme != "data":
            path = unquote(uri.path)
            local = posixpath.normpath(posixpath.join(self.base, path))
            require(not uri.scheme and not uri.netloc and path and not path.startswith("/") and local in self.allowed,
                    f"unlisted or remote preview dependency: {fields[attr]}")
        if tag == "script" and self.in_script:
            self.executable = True

    def handle_data(self, data):
        if self.in_script and data.strip():
            self.executable = True

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_script = False


def deliverables(d, motion, get):
    require(d["code"] in ("A", "B"), "freeze the anonymous candidate code A or B before review")
    files = {k: get(d["files"][k]) for k in OUTPUTS}
    for key, ext in OUTPUTS.items():
        require(files[key].suffix.lower() == ext, f"{key}: expected {ext}")
    src = get(d["source"])
    require(src.suffix.lower() in (".blend", ".py", ".js", ".mjs", ".ts", ".cpp", ".rs", ".cs",
                                   ".ma", ".max", ".c4d", ".hip", ".vroid", ".godot"),
            "identify the editable source in stage 7 source")
    geometry(files["glb"])
    geometry(files["vrm"])
    result = check_motion.inspect(files["vrm"], [files["vrma"]], motion["bound"], motion["active"], motion["changing"])
    failures = [name for clip in result["clips"] for key in
                ("missingExpressions", "missingActive", "missingChanging") for name in clip.get(key, [])]
    require(not failures and not result["missingRequired"],
            f"missing bindings or animation samples: {result['missingRequired'] + failures}")
    verify_bones(files["vrma"], result["mappedBones"])
    player = Preview(d["files"]["preview"], set(d["extra"]) | set(d["files"].values()) | {d["source"]})
    player.feed(files["preview"].read_text("utf-8"))
    player.close()
    require(player.executable, "need an interactive HTML preview")
    return movie_duration(files["video"])


def review(d, owner, candidate, code, duration, get):
    require(d["candidate"] == candidate, "review must reference the current stage 7 digest")
    require(detail(d["reviewer"], "reviewer", 1) != detail(owner, "maker", 1),
            "need an independent reviewer")
    path = get(d["report"])
    require(path.suffix.lower() in (".txt", ".md"), "need a separate reviewer report in .txt or .md")
    report = path.read_text("utf-8")
    for key, expected in {"blind": code, **dict.fromkeys(VERDICTS, "pass")}.items():
        values = re.findall(rf"(?im)^[ \t]*{key}[ \t]*[:：][ \t]*(.*)$", report)
        require([v.strip().casefold() for v in values] == [expected.casefold()],
                f"review requires exactly one {key}: {expected} line")
    require(candidate in report and d["reviewer"] in report, "report lacks candidate or reviewer")
    quotes = set(d["observations"].values())
    require(all(quote in report for quote in quotes), "quote the reviewer's visual findings verbatim")
    for key in ("turn", "gesture"):
        window = d["windows"][key]
        start, end, finding = (window[k] for k in ("start", "end", "finding"))
        require(number(start) and number(end) and 0 <= start < end <= duration + 0.001,
                f"{key}: review window outside the video")
        detail(finding, key)
        require(finding in report and finding not in quotes, f"{key}: quote distinct findings from the report")
        quotes.add(finding)


def evaluate(root, stage, mode="check", requested=None):
    root = Path(root).resolve(strict=True)
    require(root.is_dir() and stage in PARENTS, "invalid character directory or stage")
    files, receipts, data, pictures = {}, {}, {}, {}
    duration = None

    def visit(n):
        nonlocal duration
        if n in receipts:
            return
        for prior in PARENTS[n]:
            visit(prior)
        local = {}

        def get(name):
            path = filename(root, name)
            if name not in files:
                require(path.is_file() and path.stat().st_size, f"missing or empty file {name}")
                files[name] = file_hash(path)
            local[name] = files[name]
            return path

        try:
            d = read_json(get(f"qa/{n}.json"))
            data[n] = d
            require(d.keys() == template(n).keys(), f"expected fields {list(template(n))}")
            require(d["decision"] == "pass" and d["blockers"] == [], "pending, needs revision or unresolved blockers")
            prose(d["observations"], OBS[n].split())
            require(isinstance(d["repairs"], list) and isinstance(d["extra"], list), "expected repairs and extra lists")
            if 2 <= n <= 7:
                check_visual(n, d, data[1], get)
            else:
                for repair in d["repairs"]:
                    prose(repair, REPAIR)
            for path in d["extra"]:
                get(path)
            for key in check_images(n, d["images"], get):
                require(key not in pictures, f"repeated image from stage {pictures.get(key)}")
                pictures[key] = n
            if n == 1:
                detail(d["maker"], "maker", 1)
                detail(d["origin"], "origin")
                for role in ("bound", "active", "changing"):
                    names = d["motion"][role]
                    require(isinstance(names, list) and all(isinstance(x, str) and x.strip() for x in names),
                            f"invalid motion {role}")
            elif n <= 6:
                check_shape(n, d, get)
            elif n == 7:
                duration = deliverables(d, data[1]["motion"], get)
            elif n == 8:
                review(d, data[1]["maker"], receipts[7], data[7]["code"], duration, get)
            value = digest({"stage": n, "files": local, "parents": [receipts[k] for k in PARENTS[n]]})
            record = dict(digest=value, review=digest([d["observations"], d["repairs"]]))
            if 2 <= n <= 7:
                models = [d["model"]] if n < 7 else [d["files"][k] for k in ("vrm", "glb", "vrma", "video")]
                record.update(snapshot=digest([local[k] for k in models]), repairs=digest(d["repairs"]))
            name = f"qa/{n}.receipt.json"
            dest = filename(root, name)
            if n == stage and mode != "check":
                if dest.exists():
                    previous = read_json(dest)
                    if "snapshot" in record and previous.get("snapshot") != record["snapshot"]:
                        require(d["repairs"] and previous.get("repairs") != record["repairs"],
                                "changed model or film needs a fresh before/after comparison")
                    require(previous["digest"] == value or previous["review"] != record["review"],
                            "evidence changed, recheck and record fresh observations before resealing")
                if mode == "seal":
                    require(value == requested, "review digest mismatch, prepare this revision again")
                    import tempfile
                    with tempfile.NamedTemporaryFile("wb", dir=dest.parent, delete=False) as handle:
                        handle.write(canonical(record) + b"\n")
                    Path(handle.name).replace(dest)
            else:
                require(read_json(get(name)) == record, "stale receipt, recheck this stage")
            receipts[n] = value
        except (ValueError, OSError, KeyError, IndexError, TypeError, AttributeError, OverflowError,
                RuntimeError, ImportError, struct.error, subprocess.SubprocessError) as exc:
            raise ValueError(f"stage {n}: {exc}") from exc

    visit(stage)
    return receipts[stage], files


def validate(root, stage=8):
    """Verify every relevant receipt and return relative paths and SHA-256 digests."""
    return evaluate(root, stage)[1]


def init(root):
    root = Path(root).resolve(strict=True)
    qa = filename(root, "qa")
    qa.mkdir(exist_ok=True)
    for n in PARENTS:
        p = filename(root, f"qa/{n}.json")
        if not p.exists():
            with p.open("x", encoding="utf-8") as f:
                json.dump(template(n), f, ensure_ascii=False, indent=2)
                f.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--init", action="store_true", help="add missing templates without overwriting records")
    mode.add_argument("--prepare", type=int, choices=PARENTS)
    mode.add_argument("--seal", nargs=2, metavar=("STAGE", "REVIEWED_SHA256"))
    mode.add_argument("--check", type=int, choices=PARENTS)
    args = parser.parse_args()
    try:
        if args.init:
            init(args.root)
            return
        if args.seal:
            n, code = args.seal
            out = evaluate(args.root, int(n), "seal", code)
        elif args.prepare:
            out = evaluate(args.root, args.prepare, "prepare")
            for name, sha in sorted(out[1].items()):
                print(sha, name)
        else:
            out = evaluate(args.root, args.check)
        print(out[0])
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, f"Unverified: {exc}\n")


if __name__ == "__main__":
    main()
