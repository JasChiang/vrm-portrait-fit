"""Score projected 2D landmarks with independent framing anchors and check points."""
import argparse
import json
import math
from pathlib import Path


def number(x):
    return type(x) in (float, int) and math.isfinite(x)


def point(p):
    return isinstance(p, list) and len(p) == 2 and all(map(number, p))


def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError(f"duplicate field: {k}")
        result[k] = v
    return result


def score(ref, xy, weights, checks, adjust):
    # Normalized weights affect framing and anchor error, never check error.
    def mean(f):
        return math.fsum(w * f(k) for k, w in weights.items())

    offset, scale = [0., 0.], 1.
    if adjust:
        a, b = ([mean(lambda k: pts[k][i]) for i in range(2)] for pts in (xy, ref))
        variance = mean(lambda k: math.dist(xy[k], a) ** 2)
        if variance <= 0:
            raise ValueError("coincident framing anchors")
        scale = mean(lambda k: sum((xy[k][i]-a[i]) * (ref[k][i]-b[i])
                                   for i in range(2))) / variance
        if not number(scale) or scale <= 0:
            raise ValueError("no positive framing scale; check source and view orientation")
        offset = [v - scale*u for u, v in zip(a, b)]
    delta = {k: [scale*x + t - y for x, t, y in zip(xy[k], offset, ref[k])]
             for k in (*weights, *checks)}
    def squared(k):
        return sum(x*x for x in delta[k])
    return dict(scale=scale, offset=offset, delta=delta,
                anchor_rms=math.sqrt(mean(squared)),
                check_rms=math.sqrt(math.fsum(map(squared, checks)) / len(checks)))


def compare(data):
    ref, anchors, checks = data["reference"], data["anchors"], data["checks"]
    if (not isinstance(anchors, dict) or len(anchors) < 2 or
            not all(number(w) and w > 0 for w in anchors.values())):
        raise ValueError("need at least two framing anchors with positive weights")
    if (not isinstance(checks, list) or not checks or len(set(checks)) != len(checks)
            or set(checks) & set(anchors)):
        raise ValueError("check points must be unique and separate from anchors")
    keys = [*anchors, *checks]
    if not all(isinstance(k, str) and k.strip() and point(ref.get(k)) for k in keys):
        raise ValueError("need named visible reference points in [x, y] pixels")
    if len({tuple(ref[k]) for k in anchors}) < 2:
        raise ValueError("coincident reference anchors")
    total = math.fsum(anchors.values())
    weights = {k: w / total for k, w in anchors.items()}
    views = data["views"]
    if not isinstance(views, dict) or not views:
        raise ValueError("missing candidate projections")
    results = {}
    for name, xy in views.items():
        if not name.strip() or not isinstance(xy, dict):
            raise ValueError("each candidate needs a name and a projection map")
        for k in keys:
            if not point(xy.get(k)):
                raise ValueError(f"{name}: missing or hidden point {k}; compare a common visible subset")
        results[name] = {mode: score(ref, xy, weights, checks, mode == "framed")
                         for mode in ("raw", "framed")}
    return dict(units="reference pixels", anchors=anchors, checks=checks, views=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("projections", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.projections.read_text("utf-8"), object_pairs_hook=unique)
        print(json.dumps(compare(data), ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as e:
        parser.error(str(e))
