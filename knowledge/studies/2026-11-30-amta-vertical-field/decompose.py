import sys, pickle
sys.path.insert(0, '/home/demian/geode')
import numpy as np
from geode.etm.stacker.grid_system import GridSystem
o = pickle.load(open('vert.pkl', 'rb'))
T = 'bra.amta'

def weights(run, sources, k=None):
    st = o[run]['stations']
    R = np.array([st[s]['vresp'] for s in sources])
    u, s, vt = np.linalg.svd(R, full_matrices=True)
    kk = GridSystem._determine_svd_truncation(s) if k is None else k
    w = st[T]['vresp'] @ (vt.T[:, :kk] / s[:kk]) @ u[:, :kk].T
    return w, s, kk

for run in ['cfg', 'tight']:
    st = o[run]['stations']
    src = [s for s in o[run]['order'] if st[s]['is_is']]
    w, s, k = weights(run, src)
    stored = [e for e in o[run]['eqs'][T] if abs(e['sigma'][2] - 0.001) < 1e-9][0]['coefs']
    diff = max(abs(stored.get(sid, 0) - wi) for sid, wi in zip(src, w))
    vU = np.array([st[sid]['v'][2] for sid in src]) * 1e3
    print(f'{run}: {len(src)} sources, k={k}, singular values {np.array2string(s, precision=2)}')
    print(f'   max |stored - recomputed weight| {diff:.2e};  sum of weights {w.sum():+.3f};  |w|_1 {np.abs(w).sum():.2f}')
    print(f'   prediction at {T}: {w @ vU:+.2f} mm/yr  (own U velocity {st[T]["v"][2]*1e3:+.2f})')
    for sid, wi, vi in sorted(zip(src, w, vU), key=lambda z: -abs(z[1] * z[2])):
        print(f'      {sid:10s} w {wi:+8.3f}  vU {vi:+7.2f}  w*vU {wi*vi:+7.2f}   ({st[sid]["lon"]:.2f}, {st[sid]["lat"]:.2f})')

src8 = [s for s in o['cfg']['order'] if o['cfg']['stations'][s]['is_is']]
src13 = [s for s in o['tight']['order'] if o['tight']['stations'][s]['is_is']]
w8, _, _ = weights('cfg', src8); w13, _, _ = weights('tight', src13)
v = lambda run, src: np.array([o[run]['stations'][s]['v'][2] for s in src]) * 1e3
print('\ncross terms (prediction at bra.amta, mm/yr):')
print(f'   8 sources,  cfg velocities   {w8 @ v("cfg", src8):+7.2f}')
print(f'   8 sources,  tight velocities {w8 @ v("tight", src8):+7.2f}   <- velocities change only')
print(f'   13 sources, cfg velocities   {w13 @ v("cfg", src13):+7.2f}   <- weights change only')
print(f'   13 sources, tight velocities {w13 @ v("tight", src13):+7.2f}')
print('\ntruncation sweep, 13 sources, tight velocities:')
for k in range(4, 14):
    w, _, _ = weights('tight', src13, k); print(f'   k={k:2d}  pred {w @ v("tight", src13):+8.2f}  sum w {w.sum():+7.3f}  |w|_1 {np.abs(w).sum():7.2f}')
print('truncation sweep, 8 sources, cfg velocities:')
for k in range(3, 9):
    w, _, _ = weights('cfg', src8, k); print(f'   k={k:2d}  pred {w @ v("cfg", src8):+8.2f}  sum w {w.sum():+7.3f}  |w|_1 {np.abs(w).sum():7.2f}')
