import sys, io, contextlib, pickle, warnings, logging
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
import numpy as np
from geode.Utils import stationID
st = pickle.load(open('/home/demian/pg_osu/ecuador_v4.pkl', 'rb'))
with contextlib.redirect_stdout(io.StringIO()):
    st.solve()
rows = [eq.constraint_sigma for c in st.constraint_registry.constraints['postseismic'] for eq in c.equations]
cnt = {}
for s in rows:
    k = tuple(np.round(s * 1e3, 2)); cnt[k] = cnt.get(k, 0) + 1
print('postseismic row sigmas [mm]:', cnt)
print(f'sqrt(VUW) {np.sqrt(st.variance):.5f}, dof {st.dof}, data {float(st.obs_vpv):.1f}, constraints {float(st.constraints_vpv):.1f}')
print('interseismic sources', sorted(stationID(s) for s in st.stations if s.is_interseismic))
