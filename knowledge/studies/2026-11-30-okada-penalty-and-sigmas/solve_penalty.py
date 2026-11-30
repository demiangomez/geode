"""Re-solve the version-4 Ecuador session with given Okada penalty weights and pickle a
snapshot: fit, velocities, every co/postseismic parameter, the cumulative postseismic field.
argv: tag co_w post_w rake(0/1)."""
import os, sys, io, contextlib, pickle, time, warnings, logging
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING)
os.environ['MPLBACKEND'] = 'Agg'; sys.path.insert(0, '/home/demian/geode'); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from scipy.spatial import cKDTree
from rake import RAKE
from geode.Utils import stationID
from geode.etm.stacker.diagnostics import decay_weight
from geode.etm.stacker import grid_system
HERE = os.path.dirname(os.path.abspath(__file__))
tag, co_w, post_w, rake = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), bool(int(sys.argv[4]))
RAKE['on'] = rake
t0 = time.time()
st = pickle.load(open('/home/demian/pg_osu/ecuador_v4.pkl', 'rb'))
with contextlib.redirect_stdout(io.StringIO()):
    st.update_okada_weights(co_w, co_w, constraint_type='coseismic')
    st.update_okada_weights(post_w, post_w, constraint_type='postseismic')
    st.solve()
sol = np.asarray(st.solution)
params = {}
for s in st.stations:
    sid = stationID(s)
    params[(sid, 'velocity')] = sol[:, s.get_velocity_column()].copy()
    for c in st.constraint_registry.constraints['coseismic']:
        col = s.get_coseismic_column(c.event.id)
        if col is not None:
            params[(sid, c.event.id, 'co')] = sol[:, int(np.atleast_1d(col)[0])].copy()
    for c in st.constraint_registry.constraints['postseismic']:
        col = s.get_postseismic_column(c.event.id, c.relaxation)
        if col is not None:
            params[(sid, c.event.id, 'post')] = sol[:, int(np.atleast_1d(col)[0])].copy()
gx, gy = [np.asarray(v).ravel() for v in st.grids.interpolation_grid]
pairs = np.array(sorted(cKDTree(np.column_stack([gx, gy])).query_pairs(1.05 * st.config.grid_spacing)))
comps = st._postseismic_components(len(st.sparse_stations))
epoch = st.postseismic_rate_epoch(); validity = grid_system.model_start_date(st.stations)
total = np.zeros((3, gx.size))
for c in comps:
    w = decay_weight(c, epoch, True, validity)
    if w is not None:
        total[:, c['mask']] += np.nan_to_num(np.asarray(c['grid'])) * w
jumps = np.hypot(total[0, pairs[:, 0]] - total[0, pairs[:, 1]], total[1, pairs[:, 0]] - total[1, pairs[:, 1]]) * 1e3
mis = {}
for k, stn in enumerate(st.stations):
    s_ = np.zeros(2); f_ = np.zeros(2)
    for c in comps:
        w = decay_weight(c, epoch, True, validity)
        if w is None or k not in set(c['cols'].tolist()):
            continue
        j = int(np.where(c['cols'] == k)[0][0])
        s_ += c['params'][:2, c['keep'][j]] * 1e3 * w
        vals, _ = st.fields[c['index']].get_values_at_station(stn)
        if vals is not None:
            f_ += np.array([vals[0][0], vals[1][0]]) * 1e3 * w
    mis[stationID(stn)] = float(np.hypot(*(s_ - f_)))
fields = {}
for f in st.fields:
    if f.event is not None and f.enu_field is not None:
        fields[(f.event.id, f.base_type.name)] = np.asarray(f.enu_field).copy()
out = dict(tag=tag, co_w=co_w, post_w=post_w, rake=rake, vuw=float(np.sqrt(st.variance)), params=params,
           total=total, jumps=jumps, mis=mis, fields=fields, seconds=time.time() - t0)
pickle.dump(out, open(f'{HERE}/solve_{tag}.pkl', 'wb'))
print(f'{tag}: sqrt(VUW) {out["vuw"]:.5f}  jumps>10 {int((jumps > 10).sum())}  max {jumps.max():.1f}  '
      f'stations>5mm {sum(v > 5 for v in mis.values())}  ({out["seconds"]:.0f}s)', flush=True)
