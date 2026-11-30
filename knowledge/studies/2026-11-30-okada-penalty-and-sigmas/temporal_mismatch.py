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
