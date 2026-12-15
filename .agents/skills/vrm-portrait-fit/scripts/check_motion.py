"""Read-only VRM 1.0 and VRMA expression/track inventory. Python 3 standard library."""
import argparse
import json
import math
import struct
import sys
from pathlib import Path


def glb(path, extension):
    data = path.read_bytes()
    magic, version, length = struct.unpack_from("<4sII", data)
    if magic != b"glTF" or version != 2 or length != len(data):
        raise ValueError(f"{path}: invalid GLB 2 header")
    doc, binary, pos = None, None, 12
    while pos < length:
        size, kind = struct.unpack_from("<I4s", data, pos)
        pos += 8
        if size % 4 or pos + size > length:
            raise ValueError(f"{path}: invalid chunk")
        if kind == b"JSON":
            doc = json.loads(data[pos:pos+size])
        if kind == b"BIN\0":
            binary = memoryview(data)[pos:pos+size]
        pos += size
    if not doc or extension not in doc.get("extensions", {}):
        raise ValueError(f"{path}: missing {extension}")
    if doc["extensions"][extension].get("specVersion") != "1.0":
        raise ValueError(f"{path}: expected {extension} 1.0")
    return doc, doc["extensions"][extension], binary


def at(items, i):
    if type(i) is not int or not 0 <= i < len(items):
        raise ValueError(f"bad index: {i}")
    return items[i]


def expressions(ext):
    result = {}
    for group in ("preset", "custom"):
        for name, value in ext.get("expressions", {}).get(group, {}).items():
            if name in result:
                raise ValueError(f"ambiguous expression: {name}")
            result[name] = value
    return result


def bindings(doc, exp):
    destinations = []
    for b in exp.get("morphTargetBinds", []):
        n = at(doc["nodes"], b["node"])
        mesh = at(doc["meshes"], n["mesh"])
        for p in mesh["primitives"]:
            target = at(p.get("targets", []), b["index"])
            if not target:
                raise ValueError("empty morph target")
            for a in target.values():
                at(doc["accessors"], a)
        if not 0 <= b["weight"] <= 1:
            raise ValueError("invalid morph weight")
        if b["weight"] and mesh["primitives"]:
            destinations.append([n.get("name", b["node"]), b["index"], b["weight"]])
    for key in ("materialColorBinds", "textureTransformBinds"):
        for b in exp.get(key, []):
            at(doc["materials"], b["material"])
            destinations.append([key, b["material"]])
    return destinations


def values(doc, buf, i, kind, *, vectors=False):
    a = at(doc["accessors"], i)
    if buf is None or a["componentType"] != 5126 or a["type"] != kind or "sparse" in a:
        raise ValueError("requires embedded non-sparse FLOAT " + kind)
    view = at(doc["bufferViews"], a["bufferView"])
    size = {"SCALAR": 4, "VEC3": 12, "VEC4": 16}[kind]
    step, n = view.get("byteStride", size), a["count"]
    off, start = a.get("byteOffset", 0), view.get("byteOffset", 0)
    end = off + (n-1)*step + size
    if (view.get("buffer", 0) or start < 0 or off < 0 or n <= 0 or step < size
            or step % 4 or end > view["byteLength"] or start+end > len(buf)):
        raise ValueError("invalid sampler range or external buffer")
    if vectors:
        rows = [struct.unpack_from("<" + str(size//4) + "f", buf, start+off+j*step) for j in range(n)]
        if not all(math.isfinite(x) for row in rows for x in row):
            raise ValueError("non-finite vector")
        return rows
    # VRMA stores an expression's weight in translation.x.
    result = [struct.unpack_from("<f", buf, start+off+j*step)[0] for j in range(n)]
    if not all(math.isfinite(x) for x in result):
        raise ValueError("non-finite value")
    return result


def inspect_clip(path, supported, bones):
    d, e, buf = glb(path, "VRMC_vrm_animation")
    targets = expressions(e)
    joints = e.get("humanoid", {}).get("humanBones", {})
    for mapping in (targets, joints):
        for item in mapping.values():
            at(d["nodes"], item["node"])
    if not d.get("animations"):
        raise ValueError(f"{path}: no animations")
    for index, anim in enumerate(d["animations"]):
        channels = {}
        for channel in anim["channels"]:
            target = channel["target"]
            if "node" not in target:
                continue
            key = (target["node"], target["path"])
            if key in channels:
                raise ValueError("duplicate animation target")
            channels[key] = at(anim["samplers"], channel["sampler"])
        missing, tracks = [], {}
        for name, target in targets.items():
            sampler = channels.get((target["node"], "translation"))
            if sampler is None:
                tracks[name] = {"status": "no_channel"}
                continue
            if sampler.get("interpolation", "LINEAR") not in ("STEP", "LINEAR"):
                raise ValueError(f"{name}: unsupported interpolation, inspect manually")
            time = values(d, buf, sampler["input"], "SCALAR")
            weight = values(d, buf, sampler["output"], "VEC3")
            if len(time) != len(weight) or time[0] < 0 or any(a >= b for a, b in zip(time, time[1:])):
                raise ValueError(f"{name}: invalid key times")
            if min(weight) < 0 or max(weight) > 1:
                raise ValueError(f"{name}: expression outside [0,1]")
            peak = max(range(len(weight)), key=weight.__getitem__)
            active = weight[peak] > 0
            if active and name not in supported:
                missing.append(name)
            tracks[name] = dict(status="active" if active else "zero", varying=min(weight) != max(weight),
                                peak=round(weight[peak], 7), seconds=round(time[peak], 6))
        used = {k for k, v in joints.items() if any((v["node"], p) in channels for p in ("translation", "rotation"))}
        look = e.get("lookAt", {}).get("node")
        yield dict(file=str(path), animation=index, expressions=tracks, missingExpressions=missing,
                   unmappedBoneChannels=sorted(used-bones),
                   lookAtChannel=look is not None and (look, "rotation") in channels)


def inspect(model, motions, required=(), require_active=(), require_changing=()):
    doc, e, _ = glb(model, "VRMC_vrm")
    mapped = e["humanoid"]["humanBones"]
    if not mapped:
        raise ValueError("no human bone mapping")
    for b in mapped.values():
        at(doc["nodes"], b["node"])
    bones = set(mapped)
    binds = {k: bindings(doc, v) for k, v in expressions(e).items()}
    supported = {k for k, dest in binds.items() if dest}
    clips = [c for f in motions for c in inspect_clip(f, supported, bones)]
    active, changing = set(require_active), set(require_changing)
    if (active or changing) and not clips:
        raise ValueError("--require-active and --require-changing need at least one VRMA")
    for clip in clips:
        # Keep binding failures at model level, track failures per animation.
        tracks = clip["expressions"]
        if active:
            clip["missingActive"] = sorted(k for k in active if tracks.get(k, {}).get("status") != "active")
        if changing:
            clip["missingChanging"] = sorted(k for k in changing if not tracks.get(k, {}).get("varying"))
    required_bindings = set(required) | active | changing
    return dict(model=str(model), mappedBones=sorted(bones), lookAt=e.get("lookAt", {}).get("type"),
                bindings=binds, missingRequired=sorted(required_bindings-supported), clips=clips)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("motions", type=Path, nargs="*")
    parser.add_argument("--require", action="append", default=[], metavar="EXPRESSION",
                        help="require a model binding (repeatable)")
    parser.add_argument("--require-active", action="append", default=[], metavar="EXPRESSION",
                        help="require a binding and a positive key in every animation (repeatable)")
    parser.add_argument("--require-changing", action="append", default=[], metavar="EXPRESSION",
                        help="require a binding and distinct key weights in every animation (repeatable)")
    args = parser.parse_intermixed_args()
    try:
        result = inspect(args.model, args.motions, args.require, args.require_active, args.require_changing)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        failed = any(c.get(key) for c in result["clips"]
                     for key in ("missingExpressions", "missingActive", "missingChanging"))
        return int(bool(result["missingRequired"] or failed))
    except (OSError, TypeError, AttributeError, KeyError, IndexError, ValueError, struct.error) as exc:
        print(f"Unverified: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
