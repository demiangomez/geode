import sys, pickle, warnings, logging, gc, collections
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
import numpy as np
from geode.Utils import stationID
FIVE = {'ecu.coec', 'ecu.foec', 'ecu.qui2', 'ecu.tpec', 'ecu.tsec'}
for p in ['ecuador_v4.pkl', 'ecuador_v4_borrowed_tight.pkl', 'ecuador_v4_borrowed_tight_fixed_is.pkl']:
    st = pickle.load(open('/home/demian/pg_osu/' + p, 'rb'))
    x = np.asarray(st.solution).ravel()
    by = collections.Counter(); five = 0.
    for t, cs in st.constraint_registry.constraints.items():
        for c in cs:
            for eq in c.equations:
                if not eq.is_active: continue
                r = sum((float(np.ravel(k) @ x) / s) ** 2 for k, s in zip(eq.constraint_design, eq.constraint_sigma) if np.isfinite(s))
                by[t] += r
                if t == 'interseismic' and stationID(eq.station) in FIVE: five += r
    print(f'{p:42s} dof {st.dof}  data {float(st.obs_vpv):9.1f}  constraints ' + '  '.join(f'{k} {v:.1f}' for k, v in by.items() if v)
          + f'  | interseismic rows of the five {five:.1f}')
    del st; gc.collect()
