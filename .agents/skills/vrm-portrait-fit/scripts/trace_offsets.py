#!/usr/bin/env python3
"""Compare aligned contour samples in CSV or read paired-view JSON reports."""
import argparse
import csv
from bisect import bisect_left
import json
import math
from pathlib import Path


def residuals(guide, points, col, source_col):
    """Replicate the paired report's endpoint clamp but label it and exclude it from peak selection."""
    ys = [row[0] for row in points]
    if len(ys) < 2 or any(b <= a for a, b in zip(ys, ys[1:])):
        raise ValueError("投影列的 y 須嚴格遞增，請檢查網格或描線資料")
    rows = []
    for marker in guide:
        if len(marker) <= source_col:  # jaw starts below the cheek
            continue
        y = marker[0]
        i = min(max(1, bisect_left(ys, y)), len(ys) - 1)
        t = (y - ys[i - 1]) / (ys[i] - ys[i - 1])
        x0, x1 = points[i - 1][col], points[i][col]
        dx = x0 + (x1 - x0) * min(1, max(0, t)) - marker[source_col]
        if not math.isfinite(dx):
            raise ValueError("投影含無效座標")
        rows.append((y, dx, not 0 <= t <= 1))
    return rows


def inspect(host, data, old, new):
    if len(data["angles"]) != 2 or not data["angles"][0] > 0 > data["angles"][1]:
        raise ValueError(f"{host} 須依序提供正向和反向鏡位")
    result = []
    for side, angle in enumerate(data["angles"]):
        def features(v):
            record = data["metrics"][v][side]
            if record["deg"] != angle:
                raise ValueError(f"{host} V{v} 與報告選定的比較鏡位不一致")
            return {
                "cheek": residuals(data["guide"], data[v], 1 + side, 1 + side),
                "jaw": residuals(data["guide"], data[v], 3 + side, 3 + side),
                "helix": residuals(data["ear"], data["ear" + v][side], 2, 4 + 2 * side),
            }

        before, after = features(old), features(new)
        for key, label in (("cheek", "遠頰"), ("jaw", "近顎"), ("helix", "耳廓外緣")):
            scores = []
            for v, samples in ((old, before[key]), (new, after[key])):
                score = data["metrics"][v][side][key]
                # The JSON stores projected vertices rounded to 0.01 px.
                if not samples or not math.isfinite(score) or abs(sum(abs(d) for _, d, _ in samples) / len(samples) - score) > 0.1:
                    raise ValueError(f"{host} V{v} {label} 的座標與統計不符，請重算 trace.json")
                scores.append(score)
            current = after[key]
            valid = [(y, d) for y, d, clipped in current if not clipped]
            if not valid:
                raise ValueError(f"{host} {label} 沒有同高度的投影點")
            y, d = max(valid, key=lambda p: abs(p[1]))
            bounds = ",".join(f"{row:g}" for row, _, clipped in current if clipped)
            warning = "  平均偏差增加" if scores[1] > scores[0] else ""
            edge = f"  新版超出投影範圍 y={bounds}" if bounds else ""
            result.append(f"{host} {angle:+g}° {label}  {scores[0]:.2f} → {scores[1]:.2f}"
                          f"  最大偏移 y={y:g}  Δx={d:+.2f}{warning}{edge}")
    return result


def compare_csv(path):
    groups = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = ["view", "part", "y", "guide_x", "before_x", "after_x"]
        if reader.fieldnames != fields:
            raise ValueError("CSV 欄位順序須為 " + ",".join(fields))
        for row in reader:
            if None in row or not all(v and v.strip() for v in row.values()):
                raise ValueError(f"第 {reader.line_num} 行有缺漏或多餘欄位")
            key = row["view"].strip(), row["part"].strip()
            y, guide, old, new = (float(row[k]) for k in fields[2:])
            samples = groups.setdefault(key, {})
            if y in samples or not all(map(math.isfinite, (y, guide, old, new, old-guide, new-guide))):
                raise ValueError(f"第 {reader.line_num} 行高度重複或座標無效")
            samples[y] = old-guide, new-guide
    if not groups:
        raise ValueError("缺少描線樣本")
    print("各鏡位與部位水平平均絕對差（px）。Δx = 模型投影 − 稿線，正值在畫面右方。")
    for (view, part), samples in groups.items():
        before, after = [sum(abs(pair[i]) for pair in samples.values()) / len(samples) for i in (0, 1)]
        y = max(samples, key=lambda y: abs(samples[y][1]))
        warning = "  平均偏差增加" if after > before else ""
        print(f"{view} {part}  n={len(samples)}  {before:.2f} → {after:.2f}"
              f"  最大偏移 y={y:g}  Δx={samples[y][1]:+.2f}{warning}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path, help="Aligned CSV samples or paired-view JSON")
    parser.add_argument("--host", help="Subject key in a paired-view JSON report")
    parser.add_argument("--versions", nargs=2, metavar=("OLD", "NEW"),
                        help="numeric keys in the same report, e.g. 1 2")
    args = parser.parse_args()
    try:
        if args.trace.suffix.lower() == ".csv":
            if args.host or args.versions:
                parser.error("--host 和 --versions 僅適用於 JSON 報告")
            return compare_csv(args.trace)
        data = json.loads(args.trace.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not data:
            parser.error("需提供包含角色資料的 trace.json")
        if args.host and args.host not in data:
            parser.error(f"找不到 {args.host}，可用角色有 {', '.join(data)}")
        names = [args.host] if args.host else list(data)
        keys = args.versions or sorted(data[names[0]]["metrics"], key=int)
        if len(set(keys)) != 2 or len(keys) != 2:
            parser.error("請用 --versions 指定兩個不同的版本")
        lines = [line for name in names for line in inspect(name, data[name], *keys)]
        print(f"V{keys[0]} → V{keys[1]}  水平平均絕對差（px）含端點延用。最大偏移只取實際重疊列。")
        print("Δx = 模型投影 − 稿線，正值在畫面右方。資料包含被頭髮擋住的網格。")
        print(*lines, sep="\n")
    except (OSError, ValueError, TypeError, KeyError, IndexError, csv.Error, AttributeError) as exc:
        parser.error(f"無法比較 {args.trace}，請確認角色、版本和資料格式。{exc}")


if __name__ == "__main__":
    main()
