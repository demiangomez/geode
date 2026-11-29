"""Per event, reliable sources: rms error by method, and the Okada model on each nodal plane."""
import warnings; warnings.filterwarnings('ignore')
import numpy as np
from methods import RECORDS, zero, sw, sw_damped, rcr
from evalcore2 import run

M = [('zero', zero), ('SW', sw()), ('SW+ok1', sw(1, 1, True)), ('damped', sw_damped(0.01)),
     ('RCR10 p0', rcr(lam=10, plane=0)), ('RCR10 p1', rcr(lam=10, plane=1)),
     ('Ok10 p0', rcr(lam=10, plane=0, residual=None)), ('Ok10 p1', rcr(lam=10, plane=1, residual=None))]
rows = {name: run(RECORDS, m, 'reliable') for name, m in M}
keys = sorted({(r['type'], r['event']) for r in rows['zero']})
print(f'{"constraint":24s} {"g":1s} {"n":>3s} {"|obs|":>6s} ' + ' '.join(f'{n:>8s}' for n, _ in M) + '  chosen')
for typ, ev in keys:
    rec = next(r for r in RECORDS if r['type'] == typ and r['event'] == ev)
    for g, comps in (('h', (0, 1)), ('u', (2,))):
        line = []
        sel = [x for x in rows['zero'] if x['type'] == typ and x['event'] == ev and x['comp'] in comps]
        if len(sel) < 3:
            continue
        obs = np.sqrt(np.mean([x['obs'] ** 2 for x in sel])) * 1000
        for name, _ in M:
            e = [x['err'] for x in rows[name] if x['type'] == typ and x['event'] == ev and x['comp'] in comps]
            line.append(np.sqrt(np.mean(np.square(e))) * 1000)
        best = int(np.argmin(line))
        print(f'{typ[:4]} {ev:19s} {g} {len(sel):3d} {obs:6.2f} ' +
              ' '.join(f'{v:8.2f}' + ('*' if i == best else ' ') for i, v in enumerate(line))[:-1] +
              f'  p{rec["plane"]}{"" if rec["plane_fit"] else "(def)"}')
