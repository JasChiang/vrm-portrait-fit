"""Print a character reference checklist to stdout. Never modify art or models."""
import argparse
import json
from pathlib import Path
import struct

PARTS = {
    "head": [
        ("portrait", "中性頭像，正、斜側、正側、斜後、背、俯視、仰視"),
        ("skull", "無髮、去耳飾、眼鏡與高領的正側背頭型，含耳根、後腦、下顎至肩頸"),
        ("flow", "髮旋、分線、綁點、耳前與後頸髮流，標示內外層及髮尾回捲"),
        ("hair", "髮型獨立轉面，含髮際、鬢角、耳前後與髮尾"),
        ("features", "乾淨臉皮、眼眉、虹膜、眼皮、鼻唇及耳廓拆件"),
    ],
    "body": [
        ("body", "完整全身，正面、45°、90°、135°、背面與身高基準"),
        ("inner", "去外套、去配件，保留貼身內搭與肩腰輪廓"),
        ("outer", "外套或其他外層，領、袖、衣襬與背面拆件"),
        ("hands", "左右手掌心、手背、拇指側與腕部"),
        ("feet", "鞋靴正側背、鞋底與褲腳或裙襬"),
        ("props", "配件與移除配件後的接觸面"),
    ],
}
SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".exr",
            ".svg", ".psd", ".avif", ".heic", ".bmp"}


def mesh_names(path):
    """Read only the GLB JSON chunk, including VRM in a GLB 2 container."""
    with path.open("rb") as f:
        magic, version, size, count, kind = struct.unpack("<4sIII4s", f.read(20))
        if (magic != b"glTF" or version != 2 or size != path.stat().st_size
                or kind != b"JSON" or count > size - 20):
            raise ValueError("無效的 GLB 2 容器")
        doc = json.loads(f.read(count))
    for i, node in enumerate(doc.get("nodes", [])):
        if "mesh" in node:
            mesh = doc["meshes"][node["mesh"]]
            yield node.get("name", f"node {i}"), mesh.get("name", f"mesh {node['mesh']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("art", type=Path, help="只含獲准參考圖的資料夾")
    parser.add_argument("--model", type=Path, help="可選的 GLB 或 VRM")
    parser.add_argument("--scope", choices=["head", "body", "full"], default="full")
    parser.add_argument("--materials", action="store_true", help="另列材質設定卡和底色參考，允許 JSON 色票")
    parser.add_argument("--expressions", action="store_true")
    parser.add_argument("--use", nargs=3, action="append", default=[],
                        metavar=("PART", "FILE", "EVIDENCE"), help="已目視核對的部位、相對圖檔名、視角與用途，可重複")
    parser.add_argument("--new-character", action="store_true",
                        help="新角色開模前核對必要項目。缺少紀錄時結束碼為 1")
    parser.add_argument("--maps", action="store_true", help="另核對深度與法線參考")
    parser.add_argument("--not-applicable", nargs=2, action="append", default=[],
                        metavar=("PART", "REASON"), help="部位不存在或在範圍外時註明原因")
    args = parser.parse_args()
    if not args.art.is_dir():
        parser.error("找不到原稿資料夾")
    parts = {k: text for group, rows in PARTS.items()
             if args.scope in ("full", group) for k, text in rows}
    candidates = set(SUFFIXES)
    if args.new_character:
        parts = {"main": "主立繪，外觀、比例、服裝與配色基準", **parts}
    if args.maps:
        parts["depth"] = "深度圖，已確認的 2D 稿來源、遠近方向和實際用途"
        parts["normal"] = "法線圖，已確認的 2D 稿來源、空間、通道方向和實際用途"
    if args.materials or args.new_character:
        parts["palette"] = "材質設定卡，sRGB 底色、兩級陰影、高光與線色，記錄實際用色"
        parts["flat"] = "無光影底色或標明既有光影的柔光參考"
        candidates.add(".json")
    if args.expressions or (args.new_character and args.scope != "body"):
        parts["expressions"] = "中性、半閉、閉眼、口型與表情"
    files = {p.relative_to(args.art).as_posix() for p in args.art.rglob("*")
             if p.suffix.lower() in candidates and p.is_file() and p.stat().st_size}
    evidence = {key: [] for key in parts}
    used = set()
    for key, name, note in args.use:
        if key not in parts or name not in files or not note.strip():
            parser.error(f"核對部位代號、原稿相對路徑與非空說明 {key} {name}")
        if args.new_character and name.lower().endswith(".json") and key != "palette":
            parser.error("JSON 色票無法代替設定圖")
        evidence[key].append(f"{name}（{note.strip()}）")
        used.add(name)
    for key, reason in args.not_applicable:
        if key not in parts or key == "main" or evidence[key] or not reason.strip():
            parser.error(f"部位無法標為不適用，請核對代號、重複紀錄與理由 {key}")
        evidence[key].append("不適用（" + reason.strip() + "）")
    print(f"原稿候選 {len(files)} 張。待核對代表未提供對應證據，須開圖判讀。")
    for name in sorted(files - used):
        print(f"- 尚未指定用途 {name}")
    for key, text in parts.items():
        status = "、".join(evidence[key]) or "待核對"
        print(f"- [{key}] {text}　{status}")
    if args.model:
        try:
            names = list(mesh_names(args.model))
        except (OSError, ValueError, KeyError, TypeError, IndexError, struct.error) as exc:
            parser.error(f"無法讀取模型 {exc}")
        print(f"網格節點 {len(names)} 個。名稱只用於定位，請實際切換可見性。")
        for node, mesh in names:
            print(f"- {node}" if node == mesh else f"- {node} → {mesh}")

    if args.new_character:
        missing = [key for key, records in evidence.items() if not records]
        if missing:
            print("必要項目缺少紀錄，請先核對或補圖：" + "、".join(missing))
            return 1
        print("每個項目都有紀錄。仍須目視確認視角、描線、一致性及素材來源。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
