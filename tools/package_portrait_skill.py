"""Build or verify the standalone skill, skill ZIP and project workflow ZIP."""
import argparse
import io
from pathlib import Path
import posixpath
import re
import unicodedata
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / ".agents/skills/vrm-portrait-fit"
DEST = ROOT / "share"
SINGLE = DEST / "single" / SOURCE.name / "SKILL.md"
ARCHIVE = DEST / (SOURCE.name + ".zip")
WORKFLOW = DEST / "vrm-portrait-workflow.zip"
PROJECT_FILES = ("AGENTS.md", "tools/release.py")
CHAPTERS = ("production-checks", "character-fit", "face-camera", "contour-pass", "head-neck", "hair-colour", "body-motion")
METHODS = [f"references/{name}.md" for name in CHAPTERS]
SCRIPTS = ("parts_check", "head_layers", "trace_offsets", "check_motion", "check_stage", "mesh_sections", "blind_board",
           "contour_plan", "check_response", "compare_cameras")
REQUIRED = {"SKILL.md", "agents/openai.yaml", "references/tools.md", "references/gate.md",
            *METHODS, *(f"scripts/{name}.py" for name in SCRIPTS)}
LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\n]*)\)")
HEADING = re.compile(r"^#{1,6} +(.+)$", re.M)


def source_files():
    """Allow only distributable file types. Fail if a required file disappears."""
    files, seen = {}, set()
    if SOURCE.resolve() != SOURCE:
        raise ValueError(f"Symlink in skill path: {SOURCE}")
    for path in sorted(SOURCE.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Symlink in source: {path}")
        rel = path.relative_to(SOURCE)
        if any(p.startswith(".") or p == "__pycache__" for p in rel.parts):
            continue
        name = rel.as_posix()
        key = unicodedata.normalize("NFC", name).casefold()
        if "\\" in name or ":" in name or key in seen or any(p.endswith((" ", ".")) for p in rel.parts):
            raise ValueError(f"Unsafe or duplicate name: {name}")
        seen.add(key)
        if path.is_dir():
            continue
        types = {"agents": (".yaml", ".yml"), "references": (".md",), "scripts": (".py",)}
        if name != "SKILL.md" and path.suffix not in types.get(rel.parts[0], ()):
            raise ValueError(f"Unclassified skill file: {name}")
        if not path.is_file() or not (data := path.read_bytes()).strip():
            raise ValueError(f"Expected non-empty file: {name}")
        files[name] = data
    missing = REQUIRED - files.keys()
    if missing:
        raise ValueError("Missing required files: " + ", ".join(sorted(missing)))
    return files


def anchors(name, text):
    headings = []
    for title in HEADING.findall(text):
        anchor = "".join(c for c in title.lower() if c in "-_ " or c.isalnum()).replace(" ", "-")
        if not anchor or anchor in headings:
            raise ValueError(f"Empty or ambiguous heading in {name}: {title}")
        headings.append(anchor)
    if not headings:
        raise ValueError(f"Missing heading in {name}")
    return headings


def standalone(files):
    docs = {p: b.decode("utf-8").replace("\r\n", "\n") for p, b in files.items() if p.endswith(".md")}
    targets = {name: anchors(name, text) for name, text in docs.items()}

    def resolve(match, source, inline=False):
        label, target = match.groups()
        route, marker, fragment = target.partition("#")
        name = posixpath.normpath(posixpath.join(posixpath.dirname(source), route)) if route else source
        if not target or name not in files or (marker and fragment not in targets.get(name, ())):
            raise ValueError(f"Broken link in {source}: {target}")
        if not inline:
            return match.group()
        if name not in ("SKILL.md", *METHODS):
            raise ValueError(f"Package-only link in standalone chapter {source}: {target}")
        return f"[{label}](#{fragment or targets[name][0]})"

    # Check the package-only docs and links too, before removing optional tools.
    for name, text in docs.items():
        for match in LINK.finditer(text):
            resolve(match, name)
        for script in re.findall(r"\bscripts/[\w./-]+\.py\b", text):
            if script not in files:
                raise ValueError(f"Missing script in {name}: {script}")
    main, marker, tools = docs["SKILL.md"].partition("\n## 選用工具\n")
    if not marker or not tools.strip() or re.search(r"^#{1,2} ", tools, re.M):
        raise ValueError("Expected optional tools at the end of SKILL.md")
    docs["SKILL.md"] = main
    chapters = []
    for name in ("SKILL.md", *METHODS):
        text = docs[name]
        if name != "SKILL.md":
            text = HEADING.sub(lambda m: "#" + m.group(), text)
        chapters.append(LINK.sub(lambda m: resolve(m, name, True), text).strip())
    single = "\n\n".join(chapters) + "\n"
    available = anchors("standalone", single)
    for label, target in LINK.findall(single):
        if not target.startswith("#") or target[1:] not in available:
            raise ValueError(f"Broken standalone link: {label} ({target})")
    if "references/" in single or "scripts/" in single:
        raise ValueError("Standalone skill still depends on package files")
    return single.encode("utf-8")


def package(files, folder):
    buf = io.BytesIO()
    with ZipFile(buf, "w") as z:
        for name, data in sorted(files.items()):
            item = ZipInfo(f"{folder}/{name}")  # fixed epoch, no host timestamps
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            z.writestr(item, data, compress_type=ZIP_DEFLATED)
    return buf.getvalue()


def build(check=False):
    files = source_files()
    project = {f".agents/skills/{SOURCE.name}/{name}": data for name, data in files.items()}
    for name in PROJECT_FILES:
        path = ROOT / name
        if path.resolve() != path or not path.is_file() or not (data := path.read_bytes()).strip():
            raise ValueError(f"Missing or unsafe workflow file: {name}")
        project[name] = data
    outputs = {SINGLE: standalone(files), ARCHIVE: package(files, SOURCE.name),
               WORKFLOW: package(project, "workflow")}
    for path in outputs:
        if path.resolve() != path:
            raise ValueError(f"Symlink in output path: {path}")
    if check:
        # Compare against a fresh in-memory build. Never extract an unverified archive.
        stale = [str(p) for p, data in outputs.items() if not p.is_file() or p.read_bytes() != data]
        if stale:
            raise ValueError("Missing or stale output: " + ", ".join(stale))
    else:
        for path, data in outputs.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    print("Verified" if check else "Built", *outputs, sep="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail on stale or missing outputs, without writing")
    try:
        build(parser.parse_args().check)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Packaging failed: {exc}\n")
