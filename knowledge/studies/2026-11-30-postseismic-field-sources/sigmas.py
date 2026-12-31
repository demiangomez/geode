import sys, pickle, warnings, logging
sys.path.insert(0, sys.argv[1]); warnings.filterwarnings('ignore'); logging.disable(logging.WARNING)
import numpy as np
from geode.etm.stacker.constraints import roles
st = pickle.load(open('/home/demian/pg_osu/ecuador_all.pkl', 'rb'))
new = roles.own_data_sigmas(st)
st.config.postseismic_nonsource_h_sigma, st.config.postseismic_nonsource_v_sigma = 0.003, 0.009
old = roles.own_data_sigmas(st)
lim = st.config.source_sigma_limit
h = lambda s: max(s[0], s[1]) * 1e3
rows = [(k, h(old[k]), h(new[k])) for k in new if np.all(np.isfinite(old[k])) and np.all(np.isfinite(new[k]))]
d = sorted(rows, key=lambda r: r[2] - r[1])
print('finite pairs', len(rows), 'changed by >0.01 mm:', sum(abs(r[2]-r[1]) > 0.01 for r in rows))
print('largest decreases (horizontal own-data sigma, mm, old -> new):')
for k, o, n in d[:8]: print(f'  {k}: {o:.2f} -> {n:.2f}')
near = [r for r in rows if 30 < r[1] < 60 or 30 < r[2] < 60]
print('within 30-60 mm:'); [print(f'  {k}: {o:.2f} -> {n:.2f}') for k, o, n in sorted(near, key=lambda r: r[1])]
crossed = [r for r in rows if (r[1] <= lim*1e3) != (r[2] <= lim*1e3)]
print('crossing the limit:', crossed)
inf_change = [k for k in new if np.all(np.isfinite(new[k])) != np.all(np.isfinite(old[k]))]
print('finite/infinite changes:', inf_change)
