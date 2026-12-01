"""bra.amta / bra.amtg in three solves: velocity, interseismic tie prediction and residual,
vertical velocity prior residual, and the interseismic sources."""
import sys, pickle, warnings, logging, gc
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
import numpy as np
from geode.Utils import stationID
for p in ['ecuador_v4.pkl', 'ecuador_v4_borrowed_tight_fixed_is.pkl', 'ecuador_v4_borrowed_tight.pkl']:
    st = pickle.load(open('/home/demian/pg_osu/' + p, 'rb'))
    x = np.reshape(np.asarray(st.solution), (3, st.total_parameters)); xf = np.asarray(st.solution).ravel()
    print(p, ' interseismic sources:', sorted(stationID(s) for s in st.stations if s.is_interseismic))
    for s in st.stations:
        sid = stationID(s)
        if sid not in ('bra.amta', 'bra.amtg'):
            continue
        col = int(np.atleast_1d(s.get_velocity_column())[0])
        v = x[:, col] * 1e3
        line = f'  {sid}  velocity E {v[0]:+6.2f} N {v[1]:+6.2f} U {v[2]:+6.2f} mm/yr'
        for t, cs in st.constraint_registry.constraints.items():
            if t not in ('interseismic', 'vertical_velocity'):
                continue
            for c in cs:
                for eq in c.equations:
                    if eq.station is s and eq.is_active:
                        r = np.array([float(np.ravel(k) @ xf) for k in eq.constraint_design]) * 1e3
                        if t == 'interseismic':
                            line += f' | IS field U {r[2] + v[2]:+6.2f}, tie residual E {r[0]:+5.2f} N {r[1]:+5.2f} U {r[2]:+5.2f} (sigma {eq.constraint_sigma[2]*1e3:.1f})'
                        else:
                            line += f' | vv prior residual {r[2]:+5.2f}'
        print(line, flush=True)
    del st; gc.collect()
