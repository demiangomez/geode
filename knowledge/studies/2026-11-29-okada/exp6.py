"""Coseismic: dislocation-mean variants, per event and overall (reliable sources)."""
import warnings; warnings.filterwarnings('ignore')
import numpy as np
from collections import Counter
from methods import RECORDS, zero, sw, rcr, rcr_nested_plane
from evalcore2 import run
nested = rcr_nested_plane(lam=10, residual=None)
M = [('zero', zero), ('SW', sw())]
for lam in (1, 3, 10, 30, 100):
    M.append((f'Ok l{lam:g} plane1', rcr(lam=lam, residual=None, plane=1)))
M += [('Ok l10 chosen-p', rcr(lam=10, residual=None)),
      ('Ok l10 nested-p', nested),
      ('RCR l10 nested exact', rcr_nested_plane(lam=10, residual='exact')),
      ('RCR l10 nested damped', rcr_nested_plane(lam=10, residual='damped')),
      ('Ok l10 x1.5 nested', rcr_nested_plane(lam=10, residual=None, size=1.5)),
      ('Ok l10 nested nofix', rcr_nested_plane(lam=10, residual=None, fix_depth=False))]
rows = {name: run(RECORDS, m, 'reliable', which=('coseismic',)) for name, m in M}
for g, comps in (('h', (0, 1)), ('u', (2,))):
    print(f'--- coseismic {g}: rms error per event [mm] (first column: rms of held-out values)')
    evs = sorted({x['event'] for x in rows['zero'] if x['comp'] in comps})
    print(f'{"method":24s} ' + ' '.join(f'{e[-6:]:>7s}' for e in evs) + '    all')
    for name, _ in M:
        line = []
        for e in evs:
            err = [x['err'] for x in rows[name] if x['event'] == e and x['comp'] in comps]
            line.append(np.sqrt(np.mean(np.square(err))) * 1000)
        allerr = [x['err'] for x in rows[name] if x['comp'] in comps]
        print(f'{name:24s} ' + ' '.join(f'{v:7.2f}' for v in line) + f' {np.sqrt(np.mean(np.square(allerr))) * 1000:6.2f}')
print('nested plane choices (event: plane -> count):', dict(Counter(nested.choices)))
