"""Re-solve the version-4 Ecuador session with per-field tie sigmas from sigma_budget.pkl
(the leave-one-out interpolation error, noise removed) and pickle the same snapshot as
solve_penalty.py, plus formal sigmas and each field's tie residuals.

argv: tag mode
  base         configured sigmas (3/9 mm postseismic, 20/40 mm coseismic)
  post_ml      postseismic h = max(s_h, 1 mm), v = max(s_v, 9 mm)
  post_loosen  postseismic h = max(s_h, 3 mm), v = max(s_v, 9 mm)   (only ever loosens)
  co_ml        coseismic   h = max(s_h, 1 mm), v = max(s_v, 3 mm)
A field without a leave-one-out estimate (fewer than 3 sources, zero-tied) keeps its sigma."""
import os, sys, io, contextlib, pickle, time, warnings, logging
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING)
os.environ['MPLBACKEND'] = 'Agg'; sys.path.insert(0, '/home/demian/geode')
import numpy as np
from scipy.spatial import cKDTree
from geode.Utils import stationID
from geode.etm.stacker.diagnostics import decay_weight
from geode.etm.stacker import grid_system
HERE = os.path.dirname(os.path.abspath(__file__))
tag, mode = sys.argv[1], sys.argv[2]
RULES = {'post_ml': {'postseismic': (0.001, 0.009)},
         'post_loosen': {'postseismic': (0.003, 0.009)},
         'co_ml': {'coseismic': (0.001, 0.003)},
         'base': {}}[mode]
budget = {(r['kind'], r['event']): r for r in pickle.load(open(f'{HERE}/sigma_budget.pkl', 'rb'))}
t0 = time.time()
st = pickle.load(open('/home/demian/pg_osu/ecuador_v4.pkl', 'rb'))
applied = {}
for kind, (fh, fv) in RULES.items():
    for c in st.constraint_registry.constraints[kind]:
        r = budget[(kind, c.event.id)]
        if 'n_loo' not in r:
            continue
        h = max(r['h_ml'], fh)
        v = max(r['u_ml'] if np.isfinite(r['u_ml']) else 0., fv)
        applied[(kind, c.event.id)] = (c.h_sigma, c.v_sigma, h, v)
        with contextlib.redirect_stdout(io.StringIO()):
            c.update_weights(h, v)
for k, (h0, v0, h, v) in applied.items():
    print(f'  {k[0][:4]} {k[1]:12s} {h0*1e3:5.1f}/{v0*1e3:5.1f} -> {h*1e3:5.1f}/{v*1e3:5.1f} mm')
with contextlib.redirect_stdout(io.StringIO()):
    st.solve()
sol = np.asarray(st.solution); tp = sol.shape[1]
dcov = np.diag(st.covariance)
sig = lambda col: np.sqrt(dcov[[col, col + tp, col + 2 * tp]] * st.variance)
params, sigmas = {}, {}
for s in st.stations:
    sid = stationID(s)
    col = int(np.atleast_1d(s.get_velocity_column())[0])
    params[(sid, 'velocity')] = sol[:, col].copy(); sigmas[(sid, 'velocity')] = sig(col)
    for c in st.constraint_registry.constraints['coseismic']:
        col = s.get_coseismic_column(c.event.id)
        if col is not None:
            col = int(np.atleast_1d(col)[0])
            params[(sid, c.event.id, 'co')] = sol[:, col].copy(); sigmas[(sid, c.event.id, 'co')] = sig(col)
    for c in st.constraint_registry.constraints['postseismic']:
        col = s.get_postseismic_column(c.event.id, c.relaxation)
        if col is not None:
            col = int(np.atleast_1d(col)[0])
            params[(sid, c.event.id, 'post')] = sol[:, col].copy(); sigmas[(sid, c.event.id, 'post')] = sig(col)
# each field's tie residuals (joint estimate minus the field's leave-one-out prediction)
ties = {}
x = sol.flatten()
for kind in ('coseismic', 'postseismic'):
    for c in st.constraint_registry.constraints[kind]:
        rr = []
        for eq in c.equations:
            if not eq.is_active:
                continue
            ke, kn, ku = eq.constraint_design
            det = eq.station.determines(c.event, c.relaxation) if eq.station.normal_equations is not None else False
            rr.append((stationID(eq.station), float(np.ravel(ke) @ x), float(np.ravel(kn) @ x), float(np.ravel(ku) @ x), det))
        ties[(kind, c.event.id)] = dict(res=rr, h_sigma=c.h_sigma, v_sigma=c.v_sigma)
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
out = dict(tag=tag, mode=mode, applied=applied, vuw=float(np.sqrt(st.variance)), params=params, sigmas=sigmas,
           ties=ties, total=total, jumps=jumps, mis=mis, fields=fields, seconds=time.time() - t0)
pickle.dump(out, open(f'{HERE}/sigma_{tag}.pkl', 'wb'))
print(f'{tag}: sqrt(VUW) {out["vuw"]:.5f}  jumps>10 {int((jumps > 10).sum())}  max {jumps.max():.1f}  '
      f'stations>5mm {sum(v > 5 for v in mis.values())}  ({out["seconds"]:.0f}s)', flush=True)
