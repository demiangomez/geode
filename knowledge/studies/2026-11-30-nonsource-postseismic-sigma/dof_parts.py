import sys, pickle, warnings, logging, gc
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
import numpy as np
from geode.etm.stacker.constraints.registry import constraint_rows
for path in ['/home/demian/pg_osu/ecuador_v4.pkl', '/home/demian/pg_osu/ecuador_v4_borrowed_tight.pkl']:
    st = pickle.load(open(path, 'rb'))
    rows = {k: (sum(constraint_rows(c) for c in v), sum(len(c.equations) for c in v)) for k, v in st.constraint_registry.constraints.items()}
    print(path.split('/')[-1], f'dof {st.dof} = 3*{st.total_equations} + constraints {st.total_constraints} - 3*{st.total_parameters} (+sparse {st.dof - 3*st.total_equations - st.total_constraints + 3*st.total_parameters})')
    print('   constraint rows, equations by type:', rows)
    del st; gc.collect()
