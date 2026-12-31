"""With PostseismicSumConstraint removed from the code: load the default session pickled
before the removal (it carries the constraint), re-solve, and compare with nosum.npz's
'without' solve (sum constraint at infinite sigma)."""
import sys, io, contextlib, pickle, warnings, logging
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
import numpy as np
st = pickle.load(open('/home/demian/pg_osu/ecuador_v4_borrowed_tight.pkl', 'rb'))
print('registry keys after load:', list(st.constraint_registry.constraints),
      '| order:', st.constraint_registry._application_order)
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    st.solve()
x = np.reshape(np.asarray(st.solution), (3, st.total_parameters))
ref = np.load('nosum.npz')
print(f'sqrt(VUW) {float(np.sqrt(st.variance)):.5f}, dof {st.dof}, data vpv {float(st.obs_vpv):.5f}, '
      f'constraint vpv {float(st.constraints_vpv):.5f}, interseismic sources {sum(s.is_interseismic for s in st.stations)}')
d = np.abs(x - ref['x_without'])
print(f'max |x - x(sum at infinite sigma)| = {d.max() * 1e3:.3e} mm(/yr); '
      f'relative {d.max() / np.abs(ref["x_without"]).max():.1e}')
