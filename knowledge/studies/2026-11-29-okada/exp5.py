"""Postseismic, relaxed thresholds: per event rms error by method, Okada with larger faults."""
import warnings; warnings.filterwarnings('ignore')
import numpy as np
import evalcore2
evalcore2.SIG_H = 0.025; evalcore2.SIG_U = 0.050
from methods import RECORDS, zero, sw, sw_damped, rcr
from evalcore2 import run

M = [('zero', zero), ('SW', sw()), ('SW+ok1', sw(1, 1, True)), ('SW+ok.3', sw(0.3, 0.3, True)), ('damped', sw_damped(0.01))]
for p in (0, 1):
    for size in (1, 2, 3):
        M.append((f'Ok p{p} x{size}', rcr(lam=10, plane=p, size=size, residual=None)))
rows = {name: run(RECORDS, m, 'reliable', which=('postseismic',)) for name, m in M}
keys = sorted({(r['type'], r['event']) for r in rows['zero']})
print(f'{"constraint":20s} {"g":1s} {"n":>3s} {"|obs|":>6s} ' + ' '.join(f'{n:>8s}' for n, _ in M) + '  chosen')
tot = {n: [] for n, _ in M}
for typ, ev in keys:
    rec = next(r for r in RECORDS if r['type'] == typ and r['event'] == ev)
    for g, comps in (('h', (0, 1)), ('u', (2,))):
        sel = [x for x in rows['zero'] if x['event'] == ev and x['comp'] in comps]
        if len(sel) < 3:
            continue
        obs = np.sqrt(np.mean([x['obs'] ** 2 for x in sel])) * 1000
        line = []
        for name, _ in M:
            e = [x['err'] for x in rows[name] if x['event'] == ev and x['comp'] in comps]
            line.append(np.sqrt(np.mean(np.square(e))) * 1000)
            tot[name] += [(g, v) for v in e]
        best = int(np.argmin(line))
        print(f'{ev:20s} {g} {len(sel):3d} {obs:6.2f} ' + ' '.join(f'{v:8.2f}' + ('*' if i == best else ' ') for i, v in enumerate(line))[:-1] + f'  p{rec["plane"]}')
print('all events, rms (h / u): ' + '  '.join(f'{n} {np.sqrt(np.mean([v**2 for g, v in tot[n] if g == "h"]))*1000:.1f}/{np.sqrt(np.mean([v**2 for g, v in tot[n] if g == "u"]))*1000:.1f}' for n, _ in M))
