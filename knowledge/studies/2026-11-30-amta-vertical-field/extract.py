"""Pull what the vertical interseismic interpolation needs out of the configured and the
default (non-source 0.3/0.9) solves: per full station lon, lat, vertical_response, the
interseismic flag, the solved velocity (E, N, U) and its sigma, and bra.amta's interseismic
equation (vertical coefficients on the sources' velocity columns)."""
import sys, pickle, warnings, logging, gc
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
import numpy as np
from geode.Utils import stationID
out = {}
for tag, p in [('cfg', 'ecuador_v4.pkl'), ('fix', 'ecuador_v4_borrowed_tight_fixed_is.pkl'),
               ('tight', 'ecuador_v4_borrowed_tight.pkl')]:
    st = pickle.load(open('/home/demian/pg_osu/' + p, 'rb'))
    tp = st.total_parameters
    x = np.reshape(np.asarray(st.solution), (3, tp))
    cov = np.asarray(st.covariance)
    d = {}
    colof = {}
    for s in st.stations:
        col = int(np.atleast_1d(s.get_velocity_column())[0])
        sid = stationID(s)
        colof[col] = sid
        sig = np.sqrt([cov[col + k * tp, col + k * tp] for k in range(3)])
        t = np.asarray(s.etm.solution_data.time_vector, float)
        d[sid] = dict(lon=float(s.lon), lat=float(s.lat), vresp=np.array(s.vertical_response, float),
                      is_is=bool(s.is_interseismic), v=x[:, col].copy(), sig=sig, col=col,
                      t0=float(t.min()), t1=float(t.max()), n=int(t.size))
    eqs = {}
    for c in st.constraint_registry.constraints['interseismic']:
        for eq in c.equations:
            if not eq.is_active:
                continue
            ku = np.ravel(eq.constraint_design[2])
            nz = np.nonzero(ku)[0]
            coefs = {colof.get(i - 2 * tp, f'col{i}'): float(ku[i]) for i in nz}
            eqs.setdefault(stationID(eq.station), []).append(dict(coefs=coefs, sigma=np.array(eq.constraint_sigma)))
    out[tag] = dict(stations=d, eqs=eqs, sigma0=float(np.sqrt(st.variance)),
                    order=[stationID(s) for s in st.stations])
    print(tag, 'stations', len(d), 'IS', sum(v['is_is'] for v in d.values()), 'sigma0', out[tag]['sigma0'], flush=True)
    del st, cov; gc.collect()
pickle.dump(out, open('vert.pkl', 'wb'))
