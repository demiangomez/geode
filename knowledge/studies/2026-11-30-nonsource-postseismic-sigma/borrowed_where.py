"""Borrowed ties at 0.3 / 0.9 mm: which velocities move, in which direction, and which
events' fields move most at the epoch."""
import os, sys, io, contextlib, pickle, warnings, logging, collections
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
import numpy as np
from geode.Utils import stationID
import geode.etm.stacker.constraints.postseismic as PS
from geode.etm.stacker.diagnostics import decay_weight
from geode.etm.stacker import grid_system
st = pickle.load(open('/home/demian/pg_osu/ecuador_v4.pkl', 'rb'))
b = pickle.load(open('sigma_base.pkl', 'rb'))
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
sol = np.asarray(st.solution)
dv = []
for s in st.stations:
    sid = stationID(s); col = int(np.atleast_1d(s.get_velocity_column())[0])
    d = (sol[:2, col] - b['params'][(sid, 'velocity')][:2]) * 1e3
    t = np.asarray(s.etm.solution_data.time_vector, float)
    dv.append((np.hypot(*d), sid, d, t.min(), t.max(), s.lon if hasattr(s, 'lon') else np.nan, s.lat if hasattr(s, 'lat') else np.nan))
dv.sort(key=lambda x: -x[0])
D = np.array([x[2] for x in dv])
print(f'velocity change, {len(dv)} stations: mean E {D[:,0].mean():+.2f} N {D[:,1].mean():+.2f} mm/yr; '
      f'rms about the mean {np.sqrt(np.mean(np.sum((D - D.mean(0))**2, 1))):.2f}; stations > 1 mm/yr: {int((np.hypot(*D.T) > 1).sum())}')
for h, sid, d, t0, t1, lo, la in dv[:15]:
    print(f'  {sid:10s} {h:4.2f}  E {d[0]:+5.2f} N {d[1]:+5.2f}   record {t0:.1f}-{t1:.1f}  lon {lo:7.2f} lat {la:6.2f}')
comps = st._postseismic_components(len(st.sparse_stations))
epoch = st.postseismic_rate_epoch(); validity = grid_system.model_start_date(st.stations)
bc = {c['index']: c for c in b.get('comps', [])} if 'comps' in b else None
print('keys in base pickle:', list(b.keys()))
