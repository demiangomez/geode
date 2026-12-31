"""Default solve (non-source rows 0.3/0.9 mm, 13 interseismic sources) with and without
PostseismicSumConstraint. Removal is exact: its rows at infinite sigma add 1/inf = 0 to the
normal matrix and are not counted in the dof or the residuals. Reports every parameter change
in its own units and in units of its posterior sigma (baseline solve)."""
import sys, io, contextlib, pickle, warnings, logging
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
import numpy as np
from geode.Utils import stationID
from geode.etm.stacker import grid_system
from geode.etm.stacker.constraints.postseismic import classify_station

st = pickle.load(open('/home/demian/pg_osu/ecuador_v4_borrowed_tight.pkl', 'rb'))
tp = st.total_parameters
x_stored = np.reshape(np.asarray(st.solution), (3, tp)).copy()

def run():
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        st.solve()
    x = np.reshape(np.asarray(st.solution), (3, tp)).copy()
    sig = np.sqrt(np.diag(np.asarray(st.covariance))).reshape(3, tp).copy()
    vpv = {}
    for s in st.stations:
        ne = s.normal_equations; r = ne.parameter_range
        vpv[stationID(s)] = sum(float(ne.weighted_observations[c] - 2 * x[c, r] @ np.ravel(ne.ceq[c]) + x[c, r] @ ne.neq[c] @ x[c, r]) for c in range(3))
    return dict(x=x, sig=sig, s0=float(np.sqrt(st.variance)), dof=int(st.dof), obs=float(st.obs_vpv),
                con=float(st.constraints_vpv), src=sorted(stationID(s) for s in st.stations if s.is_interseismic), vpv=vpv)

base = run()
print(f'baseline re-solve vs stored solution: max |dx| = {np.abs(base["x"] - x_stored).max() * 1e3:.2e} mm(/yr)')
sumc = st.constraint_registry.constraints['postseismic_sum'][0]
rows_base = [(eq.constraint_design, np.array(eq.constraint_sigma, float)) for eq in sumc.equations if eq.is_active]
st.update_weights(constraint_type='postseismic_sum', h_sigma=np.inf, v_sigma=np.inf)
off = run()
assert all(np.all(np.isinf(eq.constraint_sigma)) for eq in sumc.equations)

def sum_resid(x):
    xf = x.ravel()
    return sum((float(np.ravel(k) @ xf) / s) ** 2 for kk, ss in rows_base for k, s in zip(kk, ss))

print(f'\n{"":34s}{"with sum":>14s}{"without":>14s}{"change":>12s}')
for name, a, b in [('sqrt(VUW)', base['s0'], off['s0']), ('dof', base['dof'], off['dof']),
                   ('data vpv', base['obs'], off['obs']), ('constraint vpv', base['con'], off['con']),
                   ('sum-constraint rows vpv (0.3/0.9)', sum_resid(base['x']), sum_resid(off['x']))]:
    print(f'{name:34s}{a:14.5f}{b:14.5f}{b - a:+12.5f}')
print(f'sum-constraint rows removed: {len(rows_base)} equations, {3 * len(rows_base)} rows')
print(f'interseismic sources identical: {base["src"] == off["src"]} ({len(off["src"])})')

dx = (off['x'] - base['x']) * 1e3; sg = base['sig'] * 1e3; z = np.abs(dx) / sg
def report(label, items):
    # items: list of (name, col)
    if not items:
        return
    cols = np.array([c for _, c in items])
    d = np.abs(dx[:, cols]); zz = z[:, cols]
    h = np.hypot(dx[0, cols], dx[1, cols])
    ih = int(np.argmax(h)); iv = int(np.argmax(d[2])); iz = np.unravel_index(np.argmax(zz), zz.shape)
    print(f'{label:26s} n={len(items):4d}  horizontal |d| median {np.median(h):.4f} max {h.max():.4f} ({items[ih][0]})'
          f'   up |d| median {np.median(d[2]):.4f} max {d[2].max():.4f} ({items[iv][0]})'
          f'   |d|/sigma median {np.median(zz):.4f} max {zz.max():.4f} ({items[iz[1]][0]} {"ENU"[iz[0]]})')

vel = [(stationID(s), int(np.atleast_1d(s.get_velocity_column())[0])) for s in st.stations]
co, ps_src, ps_bor = [], [], []
for c in st.constraint_registry.constraints['coseismic']:
    for s in c.station_list:
        col = s.get_coseismic_column(c.event)
        if col is not None:
            co.append((f'{stationID(s)}/{c.event.id}', int(col)))
decays = []
for c in st.constraint_registry.constraints['postseismic']:
    for s in c.station_list:
        col = s.get_postseismic_column(c.event, c.relaxation)
        if col is not None and len(col):
            item = (f'{stationID(s)}/{c.event.id}', int(col[0]))
            (ps_src if classify_station(s, c.event, c.relaxation) == 'constraining' else ps_bor).append(item)
            decays.append((stationID(s), float(c.event.date.fyear), float(c.relaxation), int(col[0])))
print('\nchanges without the sum constraint (velocities mm/yr, offsets and amplitudes mm):')
report('velocities', vel)
report('coseismic offsets', co)
report('decay amplitudes, sources', ps_src)
report('decay amplitudes, borrowed', ps_bor)
def label(c):
    for s_ in st.stations:
        ne = s_.normal_equations
        if ne.parameter_start_idx <= c < ne.parameter_start_idx + ne.parameter_count:
            local = c - ne.parameter_start_idx
            for f in s_.etm.design_matrix.functions:
                if local in np.atleast_1d(f.column_index):
                    return f'{stationID(s_)} {type(f).__name__} {getattr(f, "earthquake", None) and f.earthquake.id or ""} col {local}'
            return f'{stationID(s_)} col {local}'
    return f'col {c}'
i_d = np.unravel_index(np.argmax(np.abs(dx)), dx.shape); i_z = np.unravel_index(np.argmax(z), z.shape)
print(f'largest |d|: {dx[i_d]:+.4f} at {label(i_d[1])} {"ENU"[i_d[0]]} (sigma {sg[i_d]:.3f}); '
      f'largest |d|/sigma: {z[i_z]:.4f} at {label(i_z[1])} {"ENU"[i_z[0]]}')
np.savez('nosum.npz', x_with=base['x'], x_without=off['x'], sigma_with=base['sig'])
print(f'every parameter: max |d| {np.abs(dx).max():.4f}, max |d|/sigma {z.max():.4f}, '
      f'parameters with |d|/sigma > 0.1: {int((z > 0.1).sum())} of {z.size}')

t0 = grid_system.model_start_date(st.stations); t1 = st.postseismic_rate_epoch()
g = lambda t, te, tau: np.log1p(max(t - te, 0.) / tau)
cum = {}
for sid, te, tau, col in decays:
    f = g(t1, te, tau) - g(t0, te, tau)
    cum[sid] = cum.get(sid, np.zeros(3)) + dx[:, col] * f
h = {k: np.hypot(v[0], v[1]) for k, v in cum.items()}; u = {k: abs(v[2]) for k, v in cum.items()}
kh = max(h, key=h.get); ku = max(u, key=u.get)
print(f'station cumulative postseismic change {t0:.2f}-{t1:.2f}: horizontal median {np.median(list(h.values())):.3f} '
      f'max {h[kh]:.3f} mm ({kh}); up median {np.median(list(u.values())):.3f} max {u[ku]:.3f} mm ({ku})')
dv = {k: off['vpv'][k] - base['vpv'][k] for k in base['vpv']}
kw = max(dv, key=lambda k: abs(dv[k]))
print(f'per-station data vpv change: largest {dv[kw]:+.2f} ({kw}); sum {sum(dv.values()):+.2f}; '
      f'stations worse {sum(v > 0 for v in dv.values())}, better {sum(v < 0 for v in dv.values())}')
