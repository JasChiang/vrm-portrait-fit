"""Validate visible guide roles and derive non-overshooting Hermite slopes."""
import argparse
import json
import math
from pathlib import Path

def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def label(x):
    return isinstance(x, str) and bool(x.strip())


def tangents(points):
    h = [b[0] - a[0] for a,b in zip(points,points[1:])]
    if not h or min(h) <= 0:
        raise ValueError("split into segments with increasing independent coordinate")
    d = [(b[1] - a[1])/step for a,b,step in zip(points, points[1:], h)]
    m = [d[0]]
    for i,j,a,b in zip(h,h[1:],d,d[1:]):
        m.append(0 if a*b <= 0 else 3*(i+j)/((2*j+i)/a+(j+2*i)/b))
    return m+[d[-1]]

def validate(plan):
    seen, result, roles, training, test = set(), {}, set(), set(), set()
    for view in plan['views']:
        name = view['name']
        if not label(name) or name in seen or not label(view['calibration']):
            raise ValueError("duplicate name or missing calibration")
        seen.add(name)
        if not number(view['angle']):
            raise ValueError("angle must be a finite number of degrees")
        angle = view['angle'] % 360
        if view['use']=='holdout':
            if view.get('fit'): raise ValueError("held-out view has control points")
            test.add(angle)
            continue
        if view['use']!='fit': raise ValueError("unknown view role")
        training.add(angle)
        result[name] = {}
        for role, line in view['fit'].items():
            pts = line['points']
            if (not label(role) or not label(line['controls']) or not isinstance(pts, list)
                    or len(pts) < 2 or not all(isinstance(p, list) and len(p) == 2
                                              and all(map(number, p)) for p in pts)):
                raise ValueError("invalid guide or missing control")
            roles.add(role)
            axis = line.get('axis')
            if axis not in (None,'x','y'): raise ValueError("unknown axis")
            if role in {'front_edge', 'profile', 'jaw', 'ear_root'} and not axis:
                raise ValueError(f'missing interpolation axis for {role}')
            if axis:
                xy = pts if axis=='x' else [p[::-1] for p in pts]
                result[name][role] = [p+[m] for p,m in zip(xy,tangents(xy))]
    missing = {'front_edge','profile','jaw','ear_root'}-roles
    if missing: raise ValueError("incomplete test plan "+str(sorted(missing)))
    if not test or test & training: raise ValueError("need separate holdout")
    return result

if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path)
    args = parser.parse_args()
    try:
        result = validate(json.loads(args.plan.read_text('utf-8')))
        print(json.dumps(result, ensure_ascii=False, indent=1, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as e:
        parser.error(str(e))
