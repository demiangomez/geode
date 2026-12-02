import sys, pickle, warnings, logging, gc
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
from geode.Utils import stationID
roles = []
for path in ['/home/demian/pg_osu/ecuador_v4.pkl', '/home/demian/pg_osu/ecuador_v4_borrowed_tight.pkl']:
    st = pickle.load(open(path, 'rb'))
    roles.append({stationID(s): (s.is_interseismic, s.etm.solution_data.time_vector.min(), s.etm.solution_data.time_vector.max()) for s in st.stations})
    del st; gc.collect()
a, b = roles
print('interseismic sources: configured', sum(v[0] for v in a.values()), ', tightened', sum(v[0] for v in b.values()))
for k in sorted(a):
    if a[k][0] != b[k][0]:
        print(f'  {k:10s} {a[k][0]} -> {b[k][0]}   record {a[k][1]:.1f}-{a[k][2]:.1f}')
