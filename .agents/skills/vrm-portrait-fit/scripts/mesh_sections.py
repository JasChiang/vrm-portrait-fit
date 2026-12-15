"""Intersect base GLB/VRM triangles with mesh-local Y planes. No gap filling."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import struct
import sys


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def uint(n, positive=False):
    require(type(n) is int and n >= int(positive), "invalid index, offset or count")
    return n


def at(items, i):
    require(isinstance(items, list) and uint(i) < len(items), f"bad index {i}")
    return items[i]


def glb(data):
    magic, version, length = struct.unpack_from("<4sII", data)
    require((magic, version, length) == (b"glTF", 2, len(data)), "invalid GLB 2 header")
    pos = 12
    chunks = {}
    while pos < length:
        size, kind = struct.unpack_from("<I4s", data, pos)
        pos += 8
        require(size % 4 == 0 and pos + size <= length, "invalid GLB chunk")
        if kind in (b"JSON", b"BIN\0"):
            require(kind not in chunks, "duplicate GLB chunk")
            chunks[kind] = memoryview(data)[pos:pos+size]
        pos += size
    require(list(chunks) == [b"JSON", b"BIN\0"], "need embedded JSON and BIN chunks")
    doc = json.loads(bytes(chunks[b"JSON"]))
    require(doc["asset"]["version"] == "2.0", "need glTF 2.0")
    buf, blob = at(doc["buffers"], 0), chunks[b"BIN\0"]
    n = uint(buf["byteLength"], True)
    require("uri" not in buf and 0 <= len(blob)-n <= 3, "invalid embedded buffer")
    return doc, blob[:n]


def read_accessor(doc, blob, index, positions):
    acc = at(doc["accessors"], index)
    require("sparse" not in acc and not acc.get("normalized"), "sparse/normalized accessor unsupported")
    expected = "VEC3" if positions else "SCALAR"
    formats = {5126: "3f"} if positions else {5121: "B", 5123: "H", 5125: "I"}
    kind = acc["componentType"]
    require(acc["type"] == expected and kind in formats,
            "need FLOAT VEC3 positions and unsigned SCALAR indices")
    unpack = struct.Struct("<" + formats[kind])
    view = at(doc["bufferViews"], acc["bufferView"])
    require(uint(view["buffer"]) == 0, "external buffers unsupported")
    require(not any(k.endswith("_meshopt_compression") for k in view.get("extensions", {})),
            "compressed buffer view unsupported")
    start, size = uint(view.get("byteOffset", 0)), uint(view["byteLength"], True)
    offset, count = uint(acc.get("byteOffset", 0)), uint(acc["count"], True)
    stride = uint(view.get("byteStride", unpack.size))
    align = 4 if positions else unpack.size
    if "byteStride" in view:
        require(positions and unpack.size <= stride <= 252 and stride % 4 == 0,
                "invalid vertex stride or strided index buffer")
    require(start % align == offset % align == 0 and start + size <= len(blob)
            and offset + (count-1)*stride + unpack.size <= size, "misaligned or out-of-bounds accessor")
    rows = [unpack.unpack_from(blob, start + offset + i*stride) for i in range(count)]
    if positions:
        require(all(math.isfinite(x) for row in rows for x in row), "nonfinite POSITION")
        return rows
    return [row[0] for row in rows]


def triangles(doc, blob, mesh):
    require(mesh["primitives"], "mesh has no primitives")
    for pi, primitive in enumerate(mesh["primitives"]):
        require(primitive.get("mode", 4) == 4, "only TRIANGLES supported")
        require("KHR_draco_mesh_compression" not in primitive.get("extensions", {}),
                "Draco compression unsupported")
        xyz = read_accessor(doc, blob, primitive["attributes"]["POSITION"], True)
        ids = (read_accessor(doc, blob, primitive["indices"], False)
               if "indices" in primitive else range(len(xyz)))
        require(len(ids) % 3 == 0 and max(ids) < len(xyz), "invalid triangle indices")
        for i in range(0, len(ids), 3):
            yield (pi, i//3), tuple(xyz[j] for j in ids[i:i+3])


def intersection(points, y):
    # Visit each edge once. Always interpolate low to high, even with reversed winding.
    hits = set()
    for a, b in zip(points, points[1:] + points[:1]):
        if a[1] == y:
            hits.add((a[0], a[2]))
        if a[1] > b[1]:
            a, b = b, a
        if a[1] < y < b[1]:
            t = (y-a[1]) / (b[1]-a[1])
            hits.add(tuple(a[k] + t*(b[k]-a[k]) for k in (0, 2)))
    return tuple(sorted(hits))


def section(faces, y):
    segments = {}
    coplanar = []
    tangencies = 0
    for source, points in faces:
        if all(p[1] == y for p in points):
            coplanar.append(source)
            continue
        hits = intersection(points, y)
        if len(hits) == 2:
            segments.setdefault(hits, []).append(source)
        elif hits:
            tangencies += 1
    degrees = Counter(point for segment in segments for point in segment)
    branches = [point for point, n in degrees.items() if n > 2]
    issues = []
    if not segments:
        issues.append("no segments")
    if coplanar:
        issues.append("coplanar faces omitted. Choose another height")
    if branches:
        issues.append("branching intersection")
    return {
        "height": y, "issues": issues, "segmentCount": len(segments),
        "openEnds": [point for point, n in degrees.items() if n == 1],
        "branches": branches, "coplanarFaces": coplanar, "pointContacts": tangencies,
        "segments": [{"xz": pair, "faces": sources} for pair, sources in segments.items()],
    }


def report(data, mesh_name, mesh_index, heights):
    require(heights and all(math.isfinite(y) for y in heights), "need finite local Y heights")
    doc, blob = glb(data)
    meshes = doc["meshes"]
    if mesh_index is None:
        matches = [i for i, mesh in enumerate(meshes) if mesh.get("name") == mesh_name]
        require(len(matches) == 1, "mesh name missing or ambiguous. Try --mesh-index")
        mesh_index = matches[0]
    mesh = at(meshes, mesh_index)
    faces = list(triangles(doc, blob, mesh))
    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        "meshIndex": mesh_index, "meshName": mesh.get("name"), "triangleCount": len(faces),
        "space": "mesh-local base POSITION, Y plane, XZ endpoints. No node, skin or morph transforms",
        "connectivity": "exact coincident endpoints only. Faces are [primitive, triangle] (zero-based)",
        "sections": [section(faces, y) for y in heights],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--mesh", help="unique mesh name (not node name)")
    target.add_argument("--mesh-index", type=int, help="zero-based mesh index")
    parser.add_argument("--height", nargs="+", action="append", required=True, type=float,
                        help="local Y values")
    args = parser.parse_args()
    try:
        heights = [y for group in args.height for y in group]
        result = report(args.model.read_bytes(), args.mesh, args.mesh_index, heights)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, TypeError, AttributeError, KeyError, struct.error) as exc:
        parser.error(f"invalid or unsupported model/section: {exc}")
    return int(any(cut["issues"] for cut in result["sections"]))


if __name__ == "__main__":
    sys.exit(main())
