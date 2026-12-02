"""Build + solve the pickle once and dump what the Okada study needs, per seismic constraint."""
import os, sys, pickle, warnings, logging, io, contextlib
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING)
os.environ['MPLBACKEND'] = 'Agg'; sys.path.insert(0, '/home/demian/geode')
import numpy as np
OUT = '/tmp/claude-1001/-home-demian-geode/595ab006-b251-4fad-9c41-036180b962ab/scratchpad/okada'

with open('/home/demian/pg_osu/ecuador_all.pkl', 'rb') as f:
    st = pickle.load(f)
from dataclasses import fields as dcf
from geode.etm.stacker.data_classes import EtmStackerConfig
from geode.etm.stacker.constraints import ConstraintRegistry
from geode.Utils import stationID
d = EtmStackerConfig()
for s in dcf(d):
    if s.name not in st.config.__dict__: st.config.__dict__[s.name] = getattr(d, s.name)
    if hasattr(st.config, '_allowed_attributes'): st.config._allowed_attributes.add(s.name)
st.constraint_registry = ConstraintRegistry()
with contextlib.redirect_stdout(io.StringIO()):
    st.build_system(None)
    st.solve(interpolate_fields=False)

tp = st.total_parameters

def own_fit(stn):
    """Station's own-data solution and covariance per component (scaled by its own s0^2)."""
    neq = stn.normal_equations
    xs, cs = [], []
    for i in range(3):
        N = neq.neq[i]; c = neq.ceq[i]
        # pseudo-inverse: a parameter the station's own data cannot determine (singular own
        # system) gets an infinite sigma rather than a crash
        Ninv = np.linalg.pinv(N, rcond=1e-12, hermitian=True)
        x = Ninv @ c
        s02 = max((neq.weighted_observations[i] - c @ x) / max(neq.dof, 1), 1e-30)
        cov = Ninv * s02
        null = np.diag(np.eye(len(N)) - Ninv @ N) > 1e-6
        cov[null, null] = np.inf
        xs.append(x); cs.append(cov)
    return xs, cs

own = {stationID(s): own_fit(s) for s in st.stations}

records = []
for key in ('coseismic', 'postseismic'):
    for c in st.constraint_registry.constraints[key]:
        if getattr(c, 'dislocation_model', None) is None or c.is_collision:
            continue
        mask = st.grids.earthquake_masks[c.event.id][c._mask_index]
        stations = c.station_list
        ncon = c.n_constraining
        rows = []
        for k, stn in enumerate(stations):
            if key == 'coseismic':
                col = stn.get_coseismic_column(c.event.id)
            else:
                col = stn.get_postseismic_column(c.event.id, c.relaxation)
            if col is None:
                continue
            col = int(np.atleast_1d(col)[0])
            local = col - stn.normal_equations.parameter_start_idx
            xs, cs = own[stationID(stn)]
            rows.append(dict(
                id=stationID(stn), lon=stn.lon, lat=stn.lat,
                role='constraining' if k < ncon else 'to_constrain',
                own=np.array([xs[i][local] for i in range(3)]),
                own_sig=np.array([np.sqrt(cs[i][local, local]) for i in range(3)]),
                stacked=np.array([st.solution[i, col] for i in range(3)]),
                stacked_sig=np.array([np.sqrt(st.covariance[i * tp + col, i * tp + col]) for i in range(3)]),
                first=float(stn.etm.solution_data.time_vector.min()),
                last=float(stn.etm.solution_data.time_vector.max()),
            ))
        fg = c.fault_geometry
        ev = c.event
        records.append(dict(
            type=key, event=ev.id, relax=c.relaxation, date=ev.date.fyear,
            lon=ev.lon, lat=ev.lat, depth=ev.depth, mag=ev.magnitude,
            strike=list(ev.strike), dip=list(ev.dip), rake=list(ev.rake),
            plane=fg.plane, plane_fit=fg.plane_was_fit,
            along_strike=fg.along_strike, down_dip=fg.down_dip,
            stations=rows, n_constraining=ncon,
            constraining_ids=[stationID(s) for s in stations[:ncon]],
            coeffs={sid: tuple(np.array(v) for v in val) for sid, val in c._constraint_coefficients.items()},
            p_tens=c._spline_tension_parameter(mask),
            grid_lon=st.grids.interpolation_geographic[0][mask],
            grid_lat=st.grids.interpolation_geographic[1][mask],
            sigma=(c.h_sigma, c.v_sigma),
        ))
        print(f'{key:11s} {ev.id:12s} M{ev.magnitude:.1f} depth {ev.depth:5.1f} plane {fg.plane} '
              f'({"fit" if fg.plane_was_fit else "default"}) stations {len(rows)} constraining {ncon}')

meta = dict(poisson=st.grids.poisson_ratio, tension=st.config.tension,
            full_grid_lon=st.grids.interpolation_geographic[0], full_grid_lat=st.grids.interpolation_geographic[1])
pickle.dump(dict(records=records, meta=meta), open(f'{OUT}/dump.pkl', 'wb'))
print('dumped', len(records), 'constraints')
