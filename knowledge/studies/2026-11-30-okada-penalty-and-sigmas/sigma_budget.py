"""Each co/postseismic field's interpolation error, from leave-one-out with the stacker's own tie
operator (SWOkada._compute_interpolation_coefficients, anchors and twin rule, penalty weight 0).

A target's leave-one-out error against its own-data estimate is
    err = (field error at the target) + (target's own-data noise) - (others' noise through k),
so its variance is s_model^2 + s_t^2 + sum k_j^2 s_j^2. s_model, the part a tie sigma should
carry, is the maximum-likelihood value given each target's noise budget (E and N pooled for
the horizontal). Writes sigma_budget.pkl: one row per constraint."""
import os, sys, pickle, time, warnings, logging
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING)
os.environ['MPLBACKEND'] = 'Agg'; sys.path.insert(0, '/home/demian/geode')
import numpy as np
from scipy.optimize import minimize_scalar
from geode.Utils import stationID
HERE = os.path.dirname(os.path.abspath(__file__))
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
    col = (stn.get_coseismic_column(c.event.id) if c.constraint_type.name == 'COSEISMIC'
           else stn.get_postseismic_column(c.event.id, c.relaxation))
    if col is None:
        return None, None
    local = int(np.atleast_1d(col)[0]) - stn.normal_equations.parameter_start_idx
    xs, cs = own[stationID(stn)]
    return (np.array([xs[i][local] for i in range(3)]),
            np.array([np.sqrt(cs[i][local, local]) for i in range(3)]))


def ml_sigma(err, noise_var):
    """Maximum-likelihood s for err_i ~ N(0, s^2 + noise_var_i)."""
    err = np.asarray(err); nv = np.asarray(noise_var)
    if err.size == 0:
        return np.nan
    f = lambda ls: np.sum(np.log(np.exp(2 * ls) + nv) + err ** 2 / (np.exp(2 * ls) + nv))
    r = minimize_scalar(f, bounds=(np.log(1e-5), np.log(1.0)), method='bounded')
    return float(np.exp(r.x))


rows = []
for kind in ('coseismic', 'postseismic'):
    for c in st.constraint_registry.constraints[kind]:
        row = dict(kind=kind, event=c.event.id, relax=c.relaxation, n_con=c.n_constraining,
                   n_to=c.n_to_constrain, zero=c.is_zero_tied, collision=c.is_collision,
                   h_sigma=c.h_sigma, v_sigma=c.v_sigma, n_eq=len(c.equations),
                   has_model=getattr(c, 'dislocation_model', None) is not None)
        rows.append(row)
        if not row['has_model'] or c.is_collision or c.n_constraining < 3:
            continue
        mask = st.grids.earthquake_masks[c.event.id][c._mask_index]
        con = c.station_list[:c.n_constraining]
        vals = {id(s): own_value(c, s) for s in con}
        ok = [s for s in con if vals[id(s)][0] is not None and np.all(np.isfinite(vals[id(s)][1]))]
        if len(ok) < 3:
            continue
        per = {'h': ([], [], [], []), 'u': ([], [], [], [])}   # err, noise var, obs, target
        for t in ok:
            v_t, s_t = vals[id(t)]
            ke, kn, ku = c._compute_interpolation_coefficients(t, ok, mask)
            others = [s for s in ok if s is not t]
            V = np.array([vals[id(s)][0] for s in others])
            S = np.array([vals[id(s)][1] for s in others])
            x = np.r_[V[:, 0], V[:, 1], V[:, 2]]
            sx2 = np.r_[S[:, 0], S[:, 1], S[:, 2]] ** 2
            for comp, k in ((0, ke), (1, kn), (2, ku)):
                g = per['h' if comp < 2 else 'u']
                g[0].append(k @ x - v_t[comp])
                g[1].append(s_t[comp] ** 2 + np.sum(k ** 2 * sx2))
                g[2].append(v_t[comp])
                g[3].append(stationID(t))
        row['n_loo'] = len(ok)
        for grp, (e, nv, o, tg) in per.items():
            e, nv, o = np.array(e), np.array(nv), np.array(o)
            row[f'{grp}_rms_err'] = float(np.sqrt(np.mean(e ** 2)))
            row[f'{grp}_rms_noise'] = float(np.sqrt(np.mean(nv)))
            row[f'{grp}_rms_obs'] = float(np.sqrt(np.mean(o ** 2)))
            row[f'{grp}_ml'] = ml_sigma(e, nv)
            # the same without the targets whose own noise exceeds 10 mm: is s_model driven
            # by the noisy ones?
            good = np.sqrt(nv) < 0.010
            row[f'{grp}_ml_quiet'] = ml_sigma(e[good], nv[good]) if good.sum() >= 3 else np.nan
            row[f'{grp}_detail'] = list(zip(tg, e, np.sqrt(nv), o))
pickle.dump(rows, open(f'{HERE}/sigma_budget.pkl', 'wb'))

print(f'{len(rows)} constraints ({time.time() - t0:.0f}s)\n')
hdr = (f"{'kind':5s} {'event':12s} {'relax':>5s} {'con':>3s} {'to':>3s} {'loo':>3s}  "
       f"{'H: obs':>7s} {'err':>6s} {'noise':>6s} {'s_ml':>6s} {'quiet':>6s}   "
       f"{'U: obs':>7s} {'err':>6s} {'noise':>6s} {'s_ml':>6s}   sigma now")
print(hdr)
for r in rows:
    lab = f"{r['kind'][:4]:5s} {r['event']:12s} {r['relax'] if r['relax'] is not None else '':>5} {r['n_con']:3d} {r['n_to']:3d}"
    if 'n_loo' not in r:
        why = 'zero-tied' if r['zero'] else ('collision' if r['collision'] else ('no model' if not r['has_model'] else '< 3 sources'))
        print(f"{lab} {'':>3s}  {why}   sigma now {r['h_sigma']*1e3:.0f}/{r['v_sigma']*1e3:.0f}")
        continue
    f = lambda k: f"{r[k] * 1e3:6.1f}" if np.isfinite(r[k]) else '     -'
    print(f"{lab} {r['n_loo']:3d}  {r['h_rms_obs']*1e3:7.1f} {f('h_rms_err')} {f('h_rms_noise')} {f('h_ml')} {f('h_ml_quiet')}   "
          f"{r['u_rms_obs']*1e3:7.1f} {f('u_rms_err')} {f('u_rms_noise')} {f('u_ml')}   {r['h_sigma']*1e3:.0f}/{r['v_sigma']*1e3:.0f}")
