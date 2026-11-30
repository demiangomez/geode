import os, sys, io, contextlib, pickle, warnings, logging
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING); sys.path.insert(0, '/home/demian/geode')
import numpy as np
st = pickle.load(open('/home/demian/pg_osu/ecuador_v4.pkl', 'rb'))
if os.environ.get('SPAN') == '1':
    import geode.etm.stacker.constraints.postseismic as PS
    from geode.etm.stacker import grid_system as _gs
    _V = _gs.model_start_date(st.stations); _o = PS.borrowed_decays
    def f(stn, events, relaxations):
        out = _o(stn, events, relaxations)
        if not out: return out
        tr = np.asarray(stn.etm.solution_data.time_vector, float)
        t = np.unique(np.r_[np.arange(_V, tr.min(), 7 / 365.25), tr]); ev = {e.id: e for e in events}
        return [(e, r, PS.decay_column(t, float(ev[e].date.fyear), r)) for e, r, _ in out]
    PS.borrowed_decays = f
with contextlib.redirect_stdout(io.StringIO()):
    st.solve()
n = sum(len(c.equations) for c in st.constraint_registry.constraints.get('postseismic_sum', []))
print(f"SPAN={os.environ.get('SPAN')}: sum-constraint equations {n}, dof {st.dof}, sqrt(VUW) {np.sqrt(st.variance):.5f}, vpv {st.variance * st.dof:.1f}")
