import sys, pickle, warnings, logging
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
import numpy as np
import geode.etm.stacker.constraints.postseismic as PS
from geode.etm.stacker import grid_system as gs
from geode.Utils import stationID
st = pickle.load(open('/home/demian/pg_osu/ecuador_v4.pkl', 'rb'))
V = gs.model_start_date(st.stations)
c = st.constraint_registry.constraints['postseismic_sum'][0]
def nkeep(cols):
    C = np.column_stack([x - x.mean() for x in cols]); w = np.linalg.eigvalsh(C.T @ C / C.shape[0])
    return int((w > PS._SUM_RCOND * w.max()).sum()), w[::-1] / w.max()
tot = [0, 0, 0]; rows = []
for stn in st.stations:
    if stn.normal_equations is None: continue
    out = PS.borrowed_decays(stn, c.events, c.relaxations)
    if not out: continue
    tr = np.asarray(stn.etm.solution_data.time_vector, float)
    t = np.unique(np.r_[np.arange(V, tr.min(), 7 / 365.25), tr]); ev = {e.id: e for e in c.events}
    span = [PS.decay_column(t, float(ev[e].date.fyear), r) for e, r, _ in out]
    a, wa = nkeep([x for _, _, x in out]); b, wb = nkeep(span)
    tot[0] += len(out); tot[1] += a; tot[2] += b
    rows.append((stationID(stn), f'{tr.min():.1f}-{tr.max():.1f}', len(out), a, b, wa))
for r in sorted(rows, key=lambda r: -r[2])[:12]:
    print(f'{r[0]:10s} {r[1]:12s} borrowed {r[2]}  eq record {r[3]}  eq span {r[4]}   record eigen ratios {np.array2string(r[5], precision=1, formatter={"float_kind": lambda x: f"{x:.0e}"})}')
print(f'stations {len(rows)}; borrowed decays {tot[0]}; equations record {tot[1]}, span {tot[2]}')
