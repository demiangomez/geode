"""Per-station weighted data residuals of three solves, in the GLS metric of the solve:
Omega_s - 2 x_s'c_s + x_s' N_s x_s per component, summed against the solver's obs_vpv, and
the change of each station against the configured solve. Reads ~/pg_osu/ecuador_v4.pkl
(3 / 9 mm everywhere), ..._borrowed_tight_fixed_is.pkl (non-source 0.3 / 0.9, interseismic
sources fixed) and ..._borrowed_tight.pkl (non-source 0.3 / 0.9, the default). Log: stn_vpv.log."""
import sys, pickle, warnings, logging, gc
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
import numpy as np
from geode.Utils import stationID
FIVE = {'ecu.coec', 'ecu.foec', 'ecu.qui2', 'ecu.tpec', 'ecu.tsec'}
NAMES = ['ecuador_v4.pkl', 'ecuador_v4_borrowed_tight_fixed_is.pkl', 'ecuador_v4_borrowed_tight.pkl']
out = {}
for p in NAMES:
    st = pickle.load(open('/home/demian/pg_osu/' + p, 'rb'))
    x = np.reshape(np.asarray(st.solution), (3, st.total_parameters))
    nbor = {}
    for c in st.constraint_registry.constraints.get('postseismic_sum', []):
        for sid, eids, _ in c.sums:
            nbor[sid] = len(eids)
    res = {}
    for stn in st.stations:
        ne = stn.normal_equations
        r = ne.parameter_range
        v = [float(ne.weighted_observations[c] - 2 * x[c, r] @ np.ravel(ne.ceq[c]) + x[c, r] @ ne.neq[c] @ x[c, r])
             for c in range(3)]
        res[stationID(stn)] = (np.array(v), ne.equation_count, nbor.get(stationID(stn), 0), bool(stn.is_interseismic))
    print(f'{p:42s} sum of stations {sum(v[0].sum() for v in res.values()):10.1f}   '
          f'solver obs_vpv {float(st.obs_vpv):10.1f}', flush=True)
    out[p] = res
    del st; gc.collect()

A, F, T = (out[n] for n in NAMES)
rows = []
for s in A:
    a, n, nb, isA = A[s]; f = F[s][0]; t, _, _, isT = T[s]
    rows.append((s, n, nb, isA, isT, a.sum(), f.sum() - a.sum(), t.sum() - a.sum(), t - a))
rows.sort(key=lambda r: r[7])
print(f"\n{'station':10s} {'epochs':>6s} {'borrowed':>8s} {'IS cfg->tight':>13s} {'vpv cfg':>9s} "
      f"{'d fixedIS':>9s} {'d tight':>9s}   dE      dN      dU    WRMS ratio")
for s, n, nb, isA, isT, a, df, dt, d in rows:
    print(f"{s:10s} {n:6d} {nb:8d} {str(isA)[0] + '->' + str(isT)[0]:>13s} {a:9.1f} {df:+9.1f} {dt:+9.1f} "
          f"{d[0]:+7.1f} {d[1]:+7.1f} {d[2]:+7.1f}  {np.sqrt((a + dt) / a):.4f}")
w = [r for r in rows if r[7] > 0]; b = [r for r in rows if r[7] < 0]
print(f"\nre-decided tight vs configured: {len(w)} stations worse (sum {sum(r[7] for r in w):+.1f}), "
      f"{len(b)} better (sum {sum(r[7] for r in b):+.1f}); net {sum(r[7] for r in rows):+.1f}")
print(f"  the five new sources: {sum(r[7] for r in rows if r[0] in FIVE):+.1f}; "
      f"all others: {sum(r[7] for r in rows if r[0] not in FIVE):+.1f}")
print(f"  others with borrowed decays: {sum(r[7] for r in rows if r[0] not in FIVE and r[2] > 0):+.1f}; "
      f"others without: {sum(r[7] for r in rows if r[0] not in FIVE and r[2] == 0):+.1f}")
wf = [r for r in rows if r[6] > 0]; bf = [r for r in rows if r[6] < 0]
print(f"fixed-sources tight vs configured: {len(wf)} worse (sum {sum(r[6] for r in wf):+.1f}), "
      f"{len(bf)} better (sum {sum(r[6] for r in bf):+.1f}); net {sum(r[6] for r in rows):+.1f}")
