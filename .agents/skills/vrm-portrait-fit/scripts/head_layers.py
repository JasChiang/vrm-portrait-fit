"""Blender background diagnostic for a static GLB. Render one camera per column."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys

import bpy
from mathutils import Vector


def view(text):
    yaw, _, pitch = text.partition("/")
    pair = float(yaw), float(pitch or 0)
    if not all(map(math.isfinite, pair)) or abs(pair[1]) >= 90:
        raise argparse.ArgumentTypeError("請指定水平角度/仰角，仰角須介於 -90 與 90 之間")
    return pair


def arguments():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("glb", type=Path)
    p.add_argument("--list", action="store_true", help="只列網格名稱")
    p.add_argument("--out", type=Path, help="新的輸出資料夾")
    p.add_argument("--head", default=r"^(Face|Head)\b")
    p.add_argument("--ear", default=r"^Ear\b")
    p.add_argument("--neck", default=r"^Neck\b")
    p.add_argument("--views", type=view, nargs="+",
                   default=[(0, 0), (45, 0), (90, 0), (125, 0), (180, 0)])
    p.add_argument("--size", type=int, default=384)
    p.add_argument("--span", type=float, help="正交視窗邊長，單位公尺")
    p.add_argument("--center", type=float, nargs=3, help="Blender 世界座標 X Y Z")
    a = p.parse_args(sys.argv[sys.argv.index("--") + 1:])
    if not a.list and not a.out:
        p.error("請指定 --out 或 --list")
    if a.size < 64 or (a.span is not None and a.span <= 0):
        p.error("影像邊長至少 64 像素，視窗高度須為正值")
    if not a.glb.is_file() or a.glb.suffix.lower() != ".glb":
        p.error("請提供 GLB 檔案")
    return a


def classify(objects, args):
    groups = {}
    for role in ("head", "ear", "neck"):
        pattern = getattr(args, role)
        if not pattern and role != "head":
            continue  # Explicitly integrated into another mesh.
        if not pattern:
            raise ValueError("請指定頭部網格")
        matches = [o for o in objects if re.search(pattern, o.name, re.I)]
        if not matches:
            raise ValueError(f"{role} 找不到網格，請先用 --list 核對名稱")
        for obj in matches:
            if obj in groups:
                raise ValueError(f"網格同時符合兩組條件 {obj.name}")
            groups[obj] = role
    return groups


def matte(name, color):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    mat.node_tree.nodes.clear()
    bsdf = mat.node_tree.nodes.new("ShaderNodeBsdfDiffuse")
    bsdf.inputs["Color"].default_value = (*color, 1)
    output = mat.node_tree.nodes.new("ShaderNodeOutputMaterial")
    mat.node_tree.links.new(bsdf.outputs[0], output.inputs[0])
    return mat


def main():
    if not bpy.app.background:
        raise RuntimeError("請在獨立 Blender 背景程序執行")
    a = arguments()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(a.glb.resolve()))
    scene = bpy.context.scene
    meshes = [o for o in scene.objects if o.type == "MESH"]
    if a.list:
        print("\n".join(sorted(o.name for o in meshes)))
        return
    groups = classify(meshes, a)
    points = [o.matrix_world @ Vector(p) for o in groups for p in o.bound_box]
    lo = Vector(min(p[i] for p in points) for i in range(3))
    hi = Vector(max(p[i] for p in points) for i in range(3))
    center = Vector(a.center) if a.center else (lo + hi) / 2
    span = a.span or max(hi - lo) * 1.14
    if not span or not math.isfinite(span):
        raise ValueError("無法計算視窗大小")
    dest = a.out.resolve()
    dest.mkdir(parents=True, exist_ok=False)
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 8
    scene.cycles.use_denoising = True
    scene.render.resolution_x = scene.render.resolution_y = a.size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "Standard"
    scene.world = bpy.data.worlds.new("Neutral")
    scene.world.use_nodes = True
    background = scene.world.node_tree.nodes.get("Background")
    background.inputs["Color"].default_value = (.94, .94, .97, 1)
    background.inputs["Strength"].default_value = .72
    for o in scene.objects:
        if o.type == "LIGHT":
            o.hide_render = True
    bpy.ops.object.light_add(type="SUN")
    key = bpy.context.object
    key.data.energy = 1.0
    key.data.angle = .25
    bpy.ops.object.camera_add()
    cam = scene.camera = bpy.context.object
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = span
    cam.data.clip_end = max(100, span * 10)
    colors = dict(head=(.48, .65, .81), ear=(.99, .53, .25), neck=(.27, .70, .53))
    clay = matte("Clay", (.61, .61, .61))
    parts = {k: matte(k, rgb) for k, rgb in colors.items()}
    rows = ["complete", "skin", "clay", "parts"]
    report = dict(sha256=hashlib.sha256(a.glb.read_bytes()).hexdigest(),
                  views=a.views, center=list(center), span=span, rows=rows,
                  groups={o.name: role for o, role in groups.items()})
    (dest / "settings.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    # Change only the imported copy. Each panel uses the same camera and relative light.
    for i, row in enumerate(rows):
        for obj in meshes:
            obj.hide_render = i > 0 and obj not in groups
        if i >= 2:
            for obj, role in groups.items():
                mat = clay if row == "clay" else parts[role]
                if not obj.material_slots:
                    obj.data.materials.append(mat)
                for slot in obj.material_slots:
                    slot.link = "OBJECT"
                    slot.material = mat
        for j, (yaw, pitch) in enumerate(a.views):
            az, el = map(math.radians, (yaw, pitch))
            direction = Vector((math.sin(az)*math.cos(el), -math.cos(az)*math.cos(el), math.sin(el)))
            cam.location = center + direction * (span * 4)
            rotation = (-direction).to_track_quat("-Z", "Y")
            cam.rotation_euler = rotation.to_euler()
            key.rotation_euler = (rotation @ Vector((.44, -.65, -1))).to_track_quat("-Z", "Y").to_euler()
            scene.render.filepath = str(dest / f"{i * len(a.views) + j:03}.png")
            bpy.ops.render.render(write_still=True)
    if shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-v", "error", "-n", "-i", str(dest / "%03d.png"),
                        "-vf", f"tile={len(a.views)}x{len(rows)}:padding=3:color=white",
                        "-frames:v", "1", str(dest / "board.png")], check=True)
    print("Saved", dest)


if __name__ == "__main__":
    main()
