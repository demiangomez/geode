"""Where does each station's postseismic history disagree with the fields at its location,
and could a temporal tie on its own parameters reach it?

Per station and postseismic field, the station's amplitude p (joint solution, 0 when it has
no parameter for the event) against the drawn field at the station f (0 when the station is
off the field's grid region). Classes:
  S  source: the station has the parameter and its own data determine it
  B  borrowed: it has the parameter, set by the ties (PostseismicSumConstraint's decays)
  F  field only: no parameter, but the field is non-zero where the station is
  P  parameter only: a parameter, but the field does not reach the station's location
Mismatch at the epoch (as solve_penalty's `mis`), over the station's record (centred: what its
data can see) and over the model span (from the validity date to the last epoch)."""
import os, sys, pickle, warnings, logging, collections
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING)
os.environ['MPLBACKEND'] = 'Agg'; sys.path.insert(0, '/home/demian/geode')
import numpy as np
from geode.Utils import stationID
from geode.etm.stacker.diagnostics import decay_weight
from geode.etm.stacker import grid_system
st = pickle.load(open('/home/demian/pg_osu/ecuador_v4.pkl', 'rb'))
# Scratch: the per-event postseismic ties of borrowed amplitudes (every target row whose
# station is not a source of the event) at 0.3 / 0.9 mm; source rows keep 3 / 9 mm. The
# record-window sum constraint is left as configured.
import io, contextlib
import geode.etm.stacker.constraints.postseismic as PS
H, V = float(os.environ.get('BH', '0.0003')), float(os.environ.get('BV', '0.0009'))
_orig_collect = PS.PostseismicConstraint.collect_constraints
TIGHT = collections.Counter()
from geode.etm.stacker import grid_system as _gs
_VALID = _gs.model_start_date(st.stations)
def _collect(self, all_stations, total_parameters, grids, **kw):
    _orig_collect(self, all_stations, total_parameters, grids, **kw)
    for eq in self.equations:
        if not np.allclose(eq.constraint_sigma, [self.h_sigma, self.h_sigma, self.v_sigma]):
            TIGHT['nearby link, kept'] += 1
            continue
        if PS.classify_station(eq.station, self.event, self.relaxation) == 'constraining':
            TIGHT['source row, kept'] += 1
            continue
        if os.environ.get('POSTVALID') == '1' and float(self.event.date.fyear) < _VALID:
            TIGHT['borrowed row, event before the validity date, kept'] += 1
            continue
        eq.constraint_sigma = np.array([H, H, V])
        TIGHT['borrowed row, zero tie' if self.is_zero_tied else 'borrowed row'] += 1
PS.PostseismicConstraint.collect_constraints = _collect
# FIXIS=1: keep the interseismic sources of the loaded (configured) session; skip the
# eligibility probe that would re-decide them.
from geode.etm.stacker.constraints import separability as _sep
from geode.Utils import stationID as _sid
IS0 = {_sid(s) for s in st.stations if s.is_interseismic}
if os.environ.get('FIXIS') == '1':
    _sep.apply_interseismic_eligibility = lambda *a, **k: {}
with contextlib.redirect_stdout(io.StringIO()):
    st.solve()
print(dict(TIGHT)); IS1 = {_sid(s) for s in st.stations if s.is_interseismic}
print(f'interseismic sources {len(IS1)}, same as configured: {IS1 == IS0}; interseismic tie equations '
      f'{sum(len(c.equations) for c in st.constraint_registry.constraints["interseismic"])}')
print(f'sqrt(VUW) {np.sqrt(st.variance):.5f}, dof {st.dof}, vpv {st.variance * st.dof:.1f}')
comps = st._postseismic_components(len(st.sparse_stations))
epoch = st.postseismic_rate_epoch(); validity = grid_system.model_start_date(st.stations)
t_end = max(float(np.max(s.etm.solution_data.time_vector)) for s in st.stations)
span = np.arange(validity, t_end, 1 / 12.)
print(f'epoch {epoch:.2f}, validity {validity:.2f}, span to {t_end:.2f}')


def wcol(c, t):
    return np.array([decay_weight(c, x, True, validity) or 0. for x in np.atleast_1d(t)])


rows = []
for k, stn in enumerate(st.stations):
    sid = stationID(stn)
    t_rec = np.asarray(stn.etm.solution_data.time_vector, float)
    for c in comps:
        f_obj = st.fields[c['index']]
        ev, relax = f_obj.event, f_obj.relaxation
        cols = c['cols'].tolist()
        has = k in cols
        p = c['params'][:, c['keep'][cols.index(k)]] * 1e3 if has else np.zeros(3)
        vals, _ = f_obj.get_values_at_station(stn)
        f = np.array([vals[j][0] for j in range(3)]) * 1e3 if vals is not None else np.zeros(3)
        if not has and (vals is None or np.hypot(f[0], f[1]) < 0.5):
            continue
        cls = ('S' if stn.determines(ev, relax) else 'B') if has and vals is not None else ('P' if has else 'F')
        d = (p - f)[:2]
        w = decay_weight(c, epoch, True, validity) or 0.
        rec = wcol(c, t_rec); rec = rec - rec.mean()
        rows.append(dict(sid=sid, ev=ev.id, cls=cls, d=d, w=w, rec=rec, spn=wcol(c, span), n=k))

by = collections.defaultdict(list)
for r in rows:
    by[r['sid']].append(r)
tot = collections.Counter(); out = []
for sid, rr in by.items():
    epoch_v = sum(r['w'] * r['d'] for r in rr)
    rec_v = sum(np.outer(r['d'], r['rec']) for r in rr)          # (2, n_epochs)
    spn_v = sum(np.outer(r['d'], r['spn']) for r in rr)
    per_cls = {cl: np.hypot(*sum((r['w'] * r['d'] for r in rr if r['cls'] == cl), np.zeros(2))) for cl in 'SBFP'}
    out.append((np.hypot(*epoch_v), sid, np.sqrt(np.mean(np.sum(rec_v ** 2, 0))), np.sqrt(np.mean(np.sum(spn_v ** 2, 0))), per_cls,
                [(r['ev'], r['cls'], round(float(r['w'] * np.hypot(*r['d'])), 1)) for r in rr if r['w'] * np.hypot(*r['d']) > 2]))
out.sort(reverse=True)
print(f"\n{'station':10s} {'epoch':>6s} {'record':>7s} {'span':>6s}   by class at the epoch (S B F P)   contributions > 2 mm")
for e, sid, rec, spn, pc, det in out:
    if e < 3:
        continue
    print(f"{sid:10s} {e:6.1f} {rec:7.1f} {spn:6.1f}   {pc['S']:4.1f} {pc['B']:4.1f} {pc['F']:4.1f} {pc['P']:4.1f}   {det}")
print(f"\nstations with an epoch mismatch > 5 mm: {sum(o[0] > 5 for o in out)}; > 3 mm: {sum(o[0] > 3 for o in out)}")
cnt = collections.Counter(r['cls'] for r in rows)
print('station-field pairs by class:', dict(cnt))

# against the configured solve
b = pickle.load(open('sigma_base.pkl', 'rb'))
sol = np.asarray(st.solution)
post = {c.event.id: c for c in st.constraint_registry.constraints['postseismic']}
ch = collections.defaultdict(list)
for s in st.stations:
    sid = stationID(s)
    col = int(np.atleast_1d(s.get_velocity_column())[0])
    d = (sol[:, col] - b['params'][(sid, 'velocity')]) * 1e3
    ch['velocity'].append((np.hypot(d[0], d[1]), sid))
    for c in st.constraint_registry.constraints['coseismic']:
        col = s.get_coseismic_column(c.event.id)
        if col is not None:
            d = (sol[:, int(np.atleast_1d(col)[0])] - b['params'][(sid, c.event.id, 'co')]) * 1e3
            ch['co'].append((np.hypot(d[0], d[1]), f'{sid}/{c.event.id}'))
    for c in st.constraint_registry.constraints['postseismic']:
        col = s.get_postseismic_column(c.event.id, c.relaxation)
        if col is not None:
            d = (sol[:, int(np.atleast_1d(col)[0])] - b['params'][(sid, c.event.id, 'post')]) * 1e3
            ch['post source' if s.determines(c.event, c.relaxation) else 'post borrowed'].append((np.hypot(d[0], d[1]), f'{sid}/{c.event.id}'))
print('\nchange against the configured solve (horizontal):')
for k, v in ch.items():
    a = np.array([x[0] for x in v]); top = sorted(v, reverse=True)[:4]
    print(f'  {k:13s} median {np.median(a):.2f} max {a.max():.2f}  ' + ', '.join(f'{n} {x:.1f}' for x, n in top))
from scipy.spatial import cKDTree
gx, gy = [np.asarray(v).ravel() for v in st.grids.interpolation_grid]
pairs = np.array(sorted(cKDTree(np.column_stack([gx, gy])).query_pairs(1.05 * st.config.grid_spacing)))
comps2 = st._postseismic_components(len(st.sparse_stations))
total = np.zeros((3, gx.size))
for c in comps2:
    w = decay_weight(c, epoch, True, validity)
    if w is not None:
        total[:, c['mask']] += np.nan_to_num(np.asarray(c['grid'])) * w
j = np.hypot(total[0, pairs[:, 0]] - total[0, pairs[:, 1]], total[1, pairs[:, 0]] - total[1, pairs[:, 1]]) * 1e3
dt = np.hypot(*(total[:2] - b['total'][:2])) * 1e3
print(f'cumulative field: steps > 10 mm {int((j > 10).sum())} (max {j.max():.1f}); largest change from the configured solve {dt.max():.2f} mm')
sums = [r for c in st.constraint_registry.constraints.get('postseismic_sum', []) for r in c.residuals(st.solution)]
print(f'sum-constraint stations {len(sums)}; residual rms over the window, largest horizontal: ' +
      ', '.join(f'{s[0]} {np.hypot(*r[:2])*1e3:.2f}' for s, r in sorted(sums, key=lambda x: -np.hypot(*x[1][:2]))[:5]))

if os.environ.get('SAVE'):
    with open(os.environ['SAVE'], 'wb') as f:
        pickle.dump(st, f, protocol=pickle.HIGHEST_PROTOCOL)
    print('saved', os.environ['SAVE'], os.path.getsize(os.environ['SAVE']))
