import warnings; warnings.filterwarnings('ignore')
import numpy as np
from collections import Counter
import evalcore2
from methods import RECORDS, zero, sw, rcr, auto_select
from evalcore2 import run
cands = {'SW': sw(), 'SW+ok1': sw(1, 1, True),
         'disloc p0': rcr(lam=10, plane=0, residual='exact'), 'disloc p1': rcr(lam=10, plane=1, residual='exact')}
auto = auto_select(cands)
for typ, sh, su in (('coseismic', 0.010, 0.020), ('postseismic', 0.025, 0.050)):
    evalcore2.SIG_H, evalcore2.SIG_U = sh, su
    for name, m in [('zero', zero), ('SW (current)', sw()), ('SW+ok1', sw(1, 1, True)), ('auto-select', auto)]:
        rows = run(RECORDS, m, 'reliable', which=(typ,))
        out = []
        for g, comps in (('h', (0, 1)), ('u', (2,))):
            e = np.array([x['err'] for x in rows if x['comp'] in comps]) * 1000
            o = np.array([x['obs'] for x in rows if x['comp'] in comps]) * 1000
            out.append(f'{g}: rms {np.sqrt(np.mean(e**2)):6.2f} skill {1 - np.sum(e**2)/np.sum(o**2):+5.2f} (n={len(e)})')
        print(f'{typ:11s} {name:14s} ' + '   '.join(out), flush=True)
c = Counter((t, e, ch) for t, e, ch in auto.choices)
by = {}
for (t, e, ch), n in c.items():
    by.setdefault((t, e), []).append(f'{ch} x{n}')
for k in sorted(by):
    print(f'  {k[0][:4]} {k[1]:12s}: ' + ', '.join(sorted(by[k])))
