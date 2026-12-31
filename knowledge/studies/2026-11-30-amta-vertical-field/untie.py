"""Re-solve the configured and the default solves with the vertical interseismic ties of
bra.amta and bra.amtg off (U sigma infinite; their 0.1 mm/yr co-location link and their
horizontal rows unchanged). The eligibility probe excludes the interseismic constraint, so the
sources are the same. Reports the sources' vertical velocities, the vertical field at
bra.amta (stored weights times the solved velocities), bra.amta's velocity and the data
residuals."""
import sys, io, contextlib, pickle, warnings, logging, gc
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
import numpy as np
from geode.Utils import stationID
import geode.etm.stacker.constraints.interseismic as IS
UNTIE = {'bra.amta', 'bra.amtg'}
_orig = IS.InterseismicConstraint.collect_constraints
def _collect(self, *a, **kw):
    r = _orig(self, *a, **kw)
    n = 0
    for eq in self.equations:
        if stationID(eq.station) in UNTIE and abs(eq.constraint_sigma[2] - self.v_sigma) < 1e-12:
            s = np.array(eq.constraint_sigma, float); s[2] = np.inf; eq.constraint_sigma = s; n += 1
    print(f'   untied {n} vertical interseismic rows', file=sys.stderr)
    return r
IS.InterseismicConstraint.collect_constraints = _collect

def stn_vpv(st, x, sid):
    for s in st.stations:
        if stationID(s) == sid:
            ne = s.normal_equations; r = ne.parameter_range
            return [float(ne.weighted_observations[c] - 2 * x[c, r] @ np.ravel(ne.ceq[c]) + x[c, r] @ ne.neq[c] @ x[c, r]) for c in range(3)]

for tag, p in [('cfg', 'ecuador_v4.pkl'), ('tight', 'ecuador_v4_borrowed_tight.pkl')]:
    st = pickle.load(open('/home/demian/pg_osu/' + p, 'rb'))
    x0 = np.reshape(np.asarray(st.solution), (3, st.total_parameters)).copy()
    vpv0 = {sid: stn_vpv(st, x0, sid) for sid in ('bra.amta', 'bra.amtg')}
    obs0, s00 = float(st.obs_vpv), float(np.sqrt(st.variance))
    with contextlib.redirect_stdout(io.StringIO()):
        st.solve()
    x = np.reshape(np.asarray(st.solution), (3, st.total_parameters))
    src = [s for s in st.stations if s.is_interseismic]
    col = {stationID(s): int(np.atleast_1d(s.get_velocity_column())[0]) for s in st.stations}
    # stored vertical weights of bra.amta's (now untied) row
    for c in st.constraint_registry.constraints['interseismic']:
        for eq in c.equations:
            if stationID(eq.station) == 'bra.amta' and np.isinf(eq.constraint_sigma[2]):
                ku = np.ravel(eq.constraint_design[2]); tp = st.total_parameters
                field0 = sum(ku[2 * tp + col[stationID(s)]] * x0[2, col[stationID(s)]] for s in src) * 1e3
                field1 = sum(ku[2 * tp + col[stationID(s)]] * x[2, col[stationID(s)]] for s in src) * 1e3
    print(f'\n{tag}: {len(src)} sources; sqrt(VUW) {s00:.5f} -> {float(np.sqrt(st.variance)):.5f}; '
          f'data vpv {obs0:.1f} -> {float(st.obs_vpv):.1f} ({float(st.obs_vpv) - obs0:+.1f})')
    print(f'   vertical field at bra.amta {field0:+.2f} -> {field1:+.2f} mm/yr; '
          f'bra.amta U {x0[2, col["bra.amta"]]*1e3:+.2f} -> {x[2, col["bra.amta"]]*1e3:+.2f}; '
          f'bra.amtg U {x0[2, col["bra.amtg"]]*1e3:+.2f} -> {x[2, col["bra.amtg"]]*1e3:+.2f}')
    for sid in ('bra.amta', 'bra.amtg'):
        v1 = stn_vpv(st, x, sid)
        print(f'   {sid} data vpv U {vpv0[sid][2]:.1f} -> {v1[2]:.1f}')
    for s in sorted(src, key=lambda s: stationID(s)):
        c_ = col[stationID(s)]
        print(f'   source {stationID(s):10s} U {x0[2, c_]*1e3:+6.2f} -> {x[2, c_]*1e3:+6.2f}')
    del st; gc.collect()
