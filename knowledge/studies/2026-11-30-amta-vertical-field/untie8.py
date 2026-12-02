"""8 interseismic sources (the configured session's, eligibility probe skipped as FIXIS=1 in
borrowed_tight.py), three solves of ~/pg_osu/ecuador_v4.pkl:
  A0  non-source 3/9 mm, bra.amta/amtg vertical ties on  (must reproduce 1.01223)
  A   non-source 3/9 mm, ties off
  B   non-source 0.3/0.9 mm, ties off"""
import sys, io, contextlib, pickle, warnings, logging, gc
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
import numpy as np
from geode.Utils import stationID
import geode.etm.stacker.constraints.interseismic as IS
import geode.etm.stacker.constraints.separability as _sep
_sep.apply_interseismic_eligibility = lambda *a, **k: {}
UNTIE = {'bra.amta', 'bra.amtg'}
STATE = {'untie': False}
_orig = IS.InterseismicConstraint.collect_constraints
def _collect(self, *a, **kw):
    r = _orig(self, *a, **kw)
    if STATE['untie']:
        for eq in self.equations:
            if stationID(eq.station) in UNTIE and abs(eq.constraint_sigma[2] - self.v_sigma) < 1e-12:
                s = np.array(eq.constraint_sigma, float); s[2] = np.inf; eq.constraint_sigma = s
    return r
IS.InterseismicConstraint.collect_constraints = _collect

def stn_vpv(st, x, sid):
    for s in st.stations:
        if stationID(s) == sid:
            ne = s.normal_equations; r = ne.parameter_range
            return [float(ne.weighted_observations[c] - 2 * x[c, r] @ np.ravel(ne.ceq[c]) + x[c, r] @ ne.neq[c] @ x[c, r]) for c in range(3)]

st = pickle.load(open('/home/demian/pg_osu/ecuador_v4.pkl', 'rb'))
col = {stationID(s): int(np.atleast_1d(s.get_velocity_column())[0]) for s in st.stations}
for tag, ns, untie in [('A0', 0.003, False), ('A', 0.003, True), ('B', 0.0003, True)]:
    st.update_nonsource_weights(ns, 3 * ns)
    STATE['untie'] = untie
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        st.solve()
    x = np.reshape(np.asarray(st.solution), (3, st.total_parameters)); tp = st.total_parameters
    src = [s for s in st.stations if s.is_interseismic]
    ku = None
    for c in st.constraint_registry.constraints['interseismic']:
        for eq in c.equations:
            if stationID(eq.station) == 'bra.amta' and eq.constraint_sigma[2] != 0.0001:
                ku = np.ravel(eq.constraint_design[2])
    field = sum(ku[2 * tp + col[stationID(s)]] * x[2, col[stationID(s)]] for s in src) * 1e3
    print(f'{tag}: {len(src)} sources, non-source {ns*1e3:.1f} mm, amta ties {"off" if untie else "on"}: '
          f'sqrt(VUW) {float(np.sqrt(st.variance)):.5f}, dof {st.dof}, data vpv {float(st.obs_vpv):.1f}; '
          f'field at amta {field:+.2f}, amta U {x[2, col["bra.amta"]]*1e3:+.2f}, amta data vpv U {stn_vpv(st, x, "bra.amta")[2]:.1f}', flush=True)
    print('    sources U: ' + '  '.join(f'{stationID(s)} {x[2, col[stationID(s)]]*1e3:+.2f}' for s in src), flush=True)
