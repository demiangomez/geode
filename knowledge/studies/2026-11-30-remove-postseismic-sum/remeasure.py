"""Re-measure, with PostseismicSumConstraint removed from the code, the comparisons that were
made while it was in the system. Reference: the configured solve stored in ecuador_v4.pkl
(8 interseismic sources, every postseismic row at 3 / 9 mm, the sum constraint present), i.e.
the solution of the paper's section 7.
  C  ecuador_v4.pkl, non-source 0.3/0.9, sources held at the 8   (the tie's effect)
  E  ecuador_v4_borrowed_tight.pkl, default (13 sources)          (the default now)
  B  as C, bra.amta / bra.amtg vertical interseismic rows off
  D  as E, bra.amta / bra.amtg vertical interseismic rows off
Per station: data vpv (GLS metric) against the reference; the cumulative postseismic
mismatch at the epoch against the fields (borrowed_tight.py's measure)."""
import sys, io, contextlib, pickle, warnings, logging, collections
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
import numpy as np
from geode.Utils import stationID
from geode.etm.stacker.diagnostics import decay_weight
from geode.etm.stacker import grid_system
import geode.etm.stacker.constraints.interseismic as IS
import geode.etm.stacker.constraints.separability as _sep

SCR = '/tmp/claude-1001/-home-demian-geode/595ab006-b251-4fad-9c41-036180b962ab/scratchpad'
ref_vpv = {k: v[0].sum() for k, v in pickle.load(open(f'{SCR}/stnvpv/stn_vpv.pkl', 'rb'))['ecuador_v4.pkl'].items()}
ref_v = {k: v['v'] for k, v in pickle.load(open(f'{SCR}/amta/vert.pkl', 'rb'))['cfg']['stations'].items()}
REF_OBS = 223882.79078  # obs_vpv of the stored configured solve (stn_vpv.log)

STATE = {'untie': False}
_orig_collect = IS.InterseismicConstraint.collect_constraints
def _collect(self, *a, **kw):
    r = _orig_collect(self, *a, **kw)
    if STATE['untie']:
        for eq in self.equations:
            if stationID(eq.station) in ('bra.amta', 'bra.amtg') and abs(eq.constraint_sigma[2] - self.v_sigma) < 1e-12:
                s = np.array(eq.constraint_sigma, float); s[2] = np.inf; eq.constraint_sigma = s
    return r
IS.InterseismicConstraint.collect_constraints = _collect
_orig_elig = _sep.apply_interseismic_eligibility

def mismatch(st):
    comps = st._postseismic_components(len(st.sparse_stations))
    epoch = st.postseismic_rate_epoch(); validity = grid_system.model_start_date(st.stations)
    by = collections.defaultdict(lambda: np.zeros(2))
    for k, stn in enumerate(st.stations):
        for c in comps:
            f_obj = st.fields[c['index']]
            cols = c['cols'].tolist(); has = k in cols
            p = c['params'][:, c['keep'][cols.index(k)]] * 1e3 if has else np.zeros(3)
            vals, _ = f_obj.get_values_at_station(stn)
            f = np.array([vals[j][0] for j in range(3)]) * 1e3 if vals is not None else np.zeros(3)
            if not has and (vals is None or np.hypot(f[0], f[1]) < 0.5):
                continue
            by[stationID(stn)] += (decay_weight(c, epoch, True, validity) or 0.) * (p - f)[:2]
    return {k: float(np.hypot(*v)) for k, v in by.items()}

def measure(st, tag, with_mismatch):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        st.solve(interpolate_fields=with_mismatch)
    x = np.reshape(np.asarray(st.solution), (3, st.total_parameters))
    vpv, dv = {}, {}
    for s in st.stations:
        sid = stationID(s); ne = s.normal_equations; r = ne.parameter_range
        vpv[sid] = sum(float(ne.weighted_observations[c] - 2 * x[c, r] @ np.ravel(ne.ceq[c]) + x[c, r] @ ne.neq[c] @ x[c, r]) for c in range(3))
        col = int(np.atleast_1d(s.get_velocity_column())[0])
        dv[sid] = (x[:, col] - ref_v[sid]) * 1e3
    d = {k: vpv[k] - ref_vpv[k] for k in vpv}
    h = np.array([np.hypot(v[0], v[1]) for v in dv.values()])
    print(f'{tag}: sources {sum(s.is_interseismic for s in st.stations)}, sqrt(VUW) {float(np.sqrt(st.variance)):.5f}, '
          f'dof {st.dof}, data vpv {float(st.obs_vpv):.1f} ({float(st.obs_vpv) - REF_OBS:+.1f} against section 7), '
          f'stations worse {sum(v > 0 for v in d.values())} of {len(d)}; bra.amta {d["bra.amta"]:+.1f}, '
          f'all but bra.amta {sum(v for k, v in d.items() if k != "bra.amta"):+.1f}; '
          f'velocity change horizontal median {np.median(h):.2f} max {h.max():.2f} mm/yr; '
          f'bra.amta U {x[2, int(np.atleast_1d([s for s in st.stations if stationID(s) == "bra.amta"][0].get_velocity_column())[0])] * 1e3:+.2f}', flush=True)
    top = sorted(d.items(), key=lambda kv: -kv[1])[:3]
    print('    largest increases: ' + ', '.join(f'{k} {v:+.1f}' for k, v in top), flush=True)
    if with_mismatch:
        m = mismatch(st)
        off = sorted([(v, k) for k, v in m.items() if v > 5], reverse=True)
        print(f'    stations > 5 mm from the cumulative postseismic field at the epoch: {len(off)} '
              + ', '.join(f'{k} {v:.1f}' for v, k in off), flush=True)

st = pickle.load(open('/home/demian/pg_osu/ecuador_v4.pkl', 'rb'))
_sep.apply_interseismic_eligibility = lambda *a, **k: {}
STATE['untie'] = False; measure(st, 'C (8 held, 0.3/0.9)', True)
STATE['untie'] = True; measure(st, 'B (8 held, 0.3/0.9, amta untied)', False)
del st
_sep.apply_interseismic_eligibility = _orig_elig
st = pickle.load(open('/home/demian/pg_osu/ecuador_v4_borrowed_tight.pkl', 'rb'))
STATE['untie'] = False; measure(st, 'E (default, 13)', True)
STATE['untie'] = True; measure(st, 'D (default, 13, amta untied)', False)
