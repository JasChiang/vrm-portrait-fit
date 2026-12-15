"""Check signed, localized responses against a predeclared control manifest."""
import argparse
import json
import math
import sys
from pathlib import Path

def number(x):
    return type(x) in (float,int) and math.isfinite(x)

def check(plan, data):
    controls = {}
    for p in plan['controls']:
        key = p['id']
        if (not all(isinstance(p[k], str) and p[k].strip() for k in ('id','part','measure'))
            or key in controls
            or not all(number(p[k]) for k in ('min_gain','max_gain','max_drift'))
            or not (0 < p['min_gain'] <= p['max_gain'] and p['max_drift'] >= 0)):
            raise ValueError('invalid control '+str(key))
        controls[key] = p
    if not controls:
        raise ValueError('empty control manifest')
    seen, base, fail, results = set(), {}, [], []
    for r in data['rows']:
        key = r['id']
        if key not in controls:
            raise ValueError('undeclared point '+str(key))
        p = controls[key]
        if not all(number(r.get(k)) for k in ('step','before','after','moved','drift')) or not r['step']:
            fail.append([key,'missing measurement or invalid step'])
            continue
        step = r['step']
        pair = key, 1 if step>0 else -1
        if pair in seen:
            fail.append([key,'duplicate direction'])
        seen.add(pair)
        if base.setdefault(key,r['before']) != r['before']:
            fail.append([key,'baseline changed'])
        gain = (r['after']-r['before'])/step
        errors=[]
        if r.get('measure')!=p['measure'] or r.get('part')!=p['part']:
            errors.append('wrong location')
        if r['moved']<=0 or type(r['moved'])!=int:
            errors.append('stationary target')
        if not p['min_gain']<=gain<=p['max_gain']:
            errors.append('signed response outside bounds')
        if not 0<=r['drift']<=p['max_drift']:
            errors.append('protected region changed')
        if errors:
            fail.append([key,step,errors])
        results.append(dict(id=key,step=step,gain=round(gain,5),ok=not errors))
    for key in controls:
        for sign in (-1,1):
            if (key,sign) not in seen:
                fail.append([key,sign,'missing direction'])
    return dict(passed=not fail,controls=len(controls),samples=len(results),failures=fail,results=results)

if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path)
    parser.add_argument('samples', type=Path)
    args = parser.parse_args()
    try:
        out = check(*(json.loads(p.read_text('utf-8')) for p in (args.plan, args.samples)))
        print(json.dumps(out, indent=2, ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as e:
        parser.error(str(e))
    sys.exit(0 if out['passed'] else 2)
