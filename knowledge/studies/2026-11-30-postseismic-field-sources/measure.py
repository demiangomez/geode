"""Re-run role assignment and solve ecuador_all.pkl with the code under argv[1]; save the
roles, source lists, sqrt(VUW), interseismic sources and solution to argv[2]."""
import sys, io, contextlib, pickle, warnings, logging, time
root, out = sys.argv[1], sys.argv[2]
sys.path.insert(0, root)
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING)
import numpy as np
import geode
assert geode.__file__.startswith(root), geode.__file__
from geode.Utils import stationID
from geode.etm.stacker.constraints import finite_fault
finite_fault._offline = True   # no ComCat; roles re-run does not rebuild fault geometry

t0 = time.time()
st = pickle.load(open('/home/demian/pg_osu/ecuador_all.pkl', 'rb'))
def roles(st):
    return {stationID(s): (dict(s.postseismic_resolved), set(s.undetermined)) for s in st.stations}
pickled_roles = roles(st)
log = io.StringIO()
with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
    st.assign_postseismic_roles()
new_roles = roles(st)
# rebuild every grid operator under this code's source list
for kind in ('coseismic', 'postseismic'):
    for c in st.constraint_registry.constraints[kind]:
        c.dislocation_model = None
with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
    st.solve(interpolate_fields=True)
post = []
for c in st.constraint_registry.constraints['postseismic']:
    post.append(dict(event=c.event.id, relax=float(c.relaxation), collision=c.is_collision,
                     loo=c.n_constraining, targets=len(c._station_list),
                     field=[stationID(s) for s in c.field_station_list],
                     model=[stationID(s) for s in c.model_station_list] if c.dislocation_model is not None else None))
labels = []
for s in st.stations:
    r = s.normal_equations.parameter_range
    labels += [(stationID(s), i) for i in range(len(np.arange(st.total_parameters)[r]))]
res = dict(pickled_roles=pickled_roles, roles=new_roles, post=post,
           sqrt_vuw=float(np.sqrt(st.variance)), dof=st.dof,
           interseismic=sorted(stationID(s) for s in st.stations if s.is_interseismic),
           x=np.asarray(st.solution), sig=np.sqrt(np.reshape(np.diag(st.covariance), (3, -1))),
           labels=labels, total_parameters=st.total_parameters, log=log.getvalue())
pickle.dump(res, open(out, 'wb'))
print(f'done in {time.time() - t0:.0f} s: sqrt(VUW) {res["sqrt_vuw"]:.5f}, {len(res["interseismic"])} interseismic sources, '
      f'roles changed by re-run: {pickled_roles != new_roles}')
