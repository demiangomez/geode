"""Leave-one-out prediction of each source's own-data estimate from the other sources, with the
stacker's own tie operator (SWOkada._compute_interpolation_coefficients: anchors, twin rule),
for a range of Okada penalty weights, with and without the rake restriction. Also how far the
drawn field departs from its own sources (smoothing). No solve: the operator alone."""
import os, sys, pickle, time, warnings, logging
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING)
os.environ['MPLBACKEND'] = 'Agg'; sys.path.insert(0, '/home/demian/geode'); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from rake import RAKE
from geode.Utils import stationID
from geode.etm.stacker.constraints.sw_okada import point_kernels
from geode.etm.stacker.constraints.sparse import dedup_colocated_stations
HERE = os.path.dirname(os.path.abspath(__file__))
WEIGHTS = [0.0, 0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0]
SIG = {'coseismic': (0.010, 0.020), 'postseismic': (0.025, 0.050)}
t0 = time.time()
st = pickle.load(open('/home/demian/pg_osu/ecuador_v4.pkl', 'rb'))

def own_fit(stn):
    neq = stn.normal_equations; xs, cs = [], []
    for i in range(3):
        N = neq.neq[i]; c = neq.ceq[i]
        Ninv = np.linalg.pinv(N, rcond=1e-12, hermitian=True)
        x = Ninv @ c
        s02 = max((neq.weighted_observations[i] - c @ x) / max(neq.dof, 1), 1e-30)
        cov = Ninv * s02
        null = np.diag(np.eye(len(N)) - Ninv @ N) > 1e-6
        cov[null, null] = np.inf
        xs.append(x); cs.append(cov)
    return xs, cs
own = {stationID(s): own_fit(s) for s in st.stations}

def own_value(c, stn):
    col = stn.get_coseismic_column(c.event.id) if c.constraint_type.name == 'COSEISMIC' else stn.get_postseismic_column(c.event.id, c.relaxation)
    if col is None:
        return None, None
    local = int(np.atleast_1d(col)[0]) - stn.normal_equations.parameter_start_idx
    xs, cs = own[stationID(stn)]
    return np.array([xs[i][local] for i in range(3)]), np.array([np.sqrt(cs[i][local, local]) for i in range(3)])

cons = [c for k in ('coseismic', 'postseismic') for c in st.constraint_registry.constraints[k]
        if getattr(c, 'dislocation_model', None) is not None and not c.is_collision and c.n_constraining >= 4]
print(f'{len(cons)} constraints with >= 4 sources ({time.time() - t0:.0f}s)', flush=True)
rows = []
for variant in ('any rake', 'rake'):
    RAKE['on'] = variant == 'rake'
    for w in WEIGHTS:
        if variant == 'rake' and w == 0:
            continue
        for c in cons:
            kind = c.constraint_type.name.lower()
            mask = st.grids.earthquake_masks[c.event.id][c._mask_index]
            c.sw_okada_h_weight = c.sw_okada_v_weight = w
            con = c.station_list[:c.n_constraining]
            vals = {id(s): own_value(c, s) for s in con}
            ok = [s for s in con if vals[id(s)][0] is not None and np.all(np.isfinite(vals[id(s)][1]))]
            if len(ok) < 4:
                continue
            sh, su = SIG[kind]
            for t in ok:
                v_t, s_t = vals[id(t)]
                ke, kn, ku = c._compute_interpolation_coefficients(t, ok, mask)
                others = [s for s in ok if s is not t]
                V = np.array([vals[id(s)][0] for s in others])          # (n, 3)
                x = np.r_[V[:, 0], V[:, 1], V[:, 2]]
                pred = np.array([ke @ x, kn @ x, ku @ x])
                for comp in range(3):
                    good = np.all(s_t[:2] < sh) if comp < 2 else s_t[2] < su
                    if good:
                        rows.append(dict(variant=variant, w=w, kind=kind, event=c.event.id, target=stationID(t),
                                         comp=comp, err=pred[comp] - v_t[comp], obs=v_t[comp], what='loo'))
            # smoothing: the drawn field's departure from its own sources
            fld = dedup_colocated_stations([s for s in ok])
            c._compute_grid_prediction_kernels(fld, mask)
            ke, kn, ku = point_kernels(c.point_operator, np.array([s.lon for s in fld]), np.array([s.lat for s in fld]))
            V = np.array([vals[id(s)][0] for s in fld]); x = np.r_[V[:, 0], V[:, 1]]
            fe, fn, fu = ke @ x, kn @ x, ku @ V[:, 2]
            for k, s in enumerate(fld):
                for comp, f in ((0, fe[k]), (1, fn[k]), (2, fu[k])):
                    rows.append(dict(variant=variant, w=w, kind=kind, event=c.event.id, target=stationID(s), comp=comp,
                                     err=f - V[k, comp], obs=V[k, comp], what='fit'))
        print(f'{variant:8s} w={w:<5g} done ({time.time() - t0:.0f}s)', flush=True)
pickle.dump(rows, open(f'{HERE}/loo_penalty.pkl', 'wb'))

import collections
def summary(what, kind, grp):
    out = collections.OrderedDict()
    for r in rows:
        if r['what'] != what or r['kind'] != kind or (r['comp'] < 2) != (grp == 'h'):
            continue
        out.setdefault((r['variant'], r['w']), []).append((r['err'], r['obs']))
    return out
for what, title in (('loo', 'leave-one-out rms error vs own-data estimate [mm] (skill)'), ('fit', 'drawn field minus its own sources, rms [mm] (fraction of signal)')):
    print(f'\n{title}')
    for kind in ('coseismic', 'postseismic'):
        for grp in ('h', 'u'):
            s = summary(what, kind, grp)
            line = []
            for (variant, w), e in s.items():
                e = np.array(e); rms = np.sqrt(np.mean(e[:, 0] ** 2)) * 1e3
                frac = 1 - np.sum(e[:, 0] ** 2) / np.sum(e[:, 1] ** 2) if what == 'loo' else np.sqrt(np.sum(e[:, 0] ** 2) / np.sum(e[:, 1] ** 2))
                line.append(f"{'R' if variant == 'rake' else ''}{w:g}: {rms:.2f} ({frac:+.2f})")
            n = len(next(iter(s.values()))) if s else 0
            print(f'  {kind:11s} {grp} (n={n}): ' + '  '.join(line))
