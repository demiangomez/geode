"""Which borrowed tie rows does 0.3 / 0.9 mm bite on, and where do the fields move?"""
import os, sys, io, contextlib, pickle, warnings, logging, collections
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
import numpy as np
from geode.Utils import stationID
import geode.etm.stacker.constraints.postseismic as PS

def borrowed_rows(st):
    x = np.asarray(st.solution).ravel(); out = {}
    for c in st.constraint_registry.constraints['postseismic']:
        for eq in c.equations:
            if not np.allclose(eq.constraint_sigma[:2], c.h_sigma) and not np.allclose(eq.constraint_sigma[:2], 0.0003):
                continue
            if PS.classify_station(eq.station, c.event, c.relaxation) == 'constraining':
                continue
            r = np.array([float(np.ravel(k) @ x) for k in eq.constraint_design]) * 1e3
            out[(stationID(eq.station), c.event.id)] = r
    return out

st = pickle.load(open('/home/demian/pg_osu/ecuador_v4.pkl', 'rb'))
r0 = borrowed_rows(st)
_orig = PS.PostseismicConstraint.collect_constraints
def _collect(self, all_stations, tp, grids, **kw):
    _orig(self, all_stations, tp, grids, **kw)
    for eq in self.equations:
        if np.allclose(eq.constraint_sigma, [self.h_sigma, self.h_sigma, self.v_sigma]) and \
           PS.classify_station(eq.station, self.event, self.relaxation) != 'constraining':
            eq.constraint_sigma = np.array([0.0003, 0.0003, 0.0009])
PS.PostseismicConstraint.collect_constraints = _collect
with contextlib.redirect_stdout(io.StringIO()):
    st.solve()
r1 = borrowed_rows(st)
h0 = {k: np.hypot(*v[:2]) for k, v in r0.items()}; h1 = {k: np.hypot(*r1[k][:2]) for k in r0 if k in r1}
a0 = np.array(list(h0.values()))
print(f'borrowed tie rows {len(h0)}: horizontal misfit (amplitude - field prediction) in the configured solve, '
      f'median {np.median(a0):.2f} mm, 90% {np.percentile(a0, 90):.2f}, max {a0.max():.2f}')
print('largest in the configured solve -> after tightening [mm]:')
for k in sorted(h0, key=lambda k: -h0[k])[:15]:
    print(f'  {k[0]:10s} {k[1]:12s} {h0[k]:5.2f} -> {h1.get(k, np.nan):5.2f}')
tot = collections.defaultdict(float)
for k, v in h0.items():
    tot[k[1]] += (v / 0.3) ** 2
print('chi2 the tightening adds per event (configured misfits at 0.3 mm):',
      ', '.join(f'{e} {v:.0f}' for e, v in sorted(tot.items(), key=lambda x: -x[1])))
