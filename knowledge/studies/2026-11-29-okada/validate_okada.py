"""okada_matrix against FaultGeometry's own Okada responses, and where the stacker's faults
reach above the ground."""
import sys
from types import SimpleNamespace
import numpy as np
sys.path.insert(0, '/home/demian/geode')
from geode.etm.stacker.constraints.fault_geometry import FaultGeometry
from lib import load, xy, okada_matrix, patch_grid

records, meta = load()
nu = meta['poisson']
worst = 0.0
seen = set()
print(f'{"event":12s} {"M":>4s} {"depth":>5s} {"dip":>5s} {"half W":>6s} {"top km":>7s}')
for rec in records:
    k = rec['plane']; strike, dip = rec['strike'][k], rec['dip'][k]
    fg = FaultGeometry.__new__(FaultGeometry)
    fg.event = SimpleNamespace(depth=rec['depth'], dip=rec['dip'])
    fg.along_strike = rec['along_strike']; fg.down_dip = rec['down_dip']
    idx = list(range(len(rec['stations'])))
    x, y = xy(rec, idx); N = len(x)
    R = np.array([[np.cos(np.deg2rad(90 - strike)), np.sin(np.deg2rad(90 - strike))],
                  [-np.sin(np.deg2rad(90 - strike)), np.cos(np.deg2rad(90 - strike))]])
    T = R @ np.array([x, y])
    n = max(1, N // 2)
    patches = fg._build_patch_grid(n, verbose=False)
    D = fg._compute_okada_horizontal(T[0], T[1], dip, nu, patches=patches)
    D = fg._rotate_okada_horizontal(D, R, N)
    ps = max(1, int(np.floor(np.sqrt(n))))
    mine = okada_matrix(x, y, rec['depth'], strike, dip, patch_grid(rec['along_strike'], rec['down_dip'], ps, ps), nu)[:2 * N]
    # stacker orders each patch (dip-slip, strike-slip); mine (strike-slip, dip-slip)
    mine_re = np.empty_like(mine); mine_re[:, 0::2] = mine[:, 1::2]; mine_re[:, 1::2] = mine[:, 0::2]
    worst = max(worst, np.abs(D - mine_re).max() / max(np.abs(D).max(), 1e-30))
    if rec['event'] not in seen:
        seen.add(rec['event'])
        top = rec['depth'] - rec['down_dip'] / 2 * np.sin(np.deg2rad(dip))
        print(f'{rec["event"]:12s} {rec["mag"]:4.1f} {rec["depth"]:5.1f} {dip:5.1f} {rec["down_dip"] / 2:6.1f} {top:7.1f}'
              f'{"   <-- above ground" if top < 0 else ""}')
print(f'okada_matrix vs FaultGeometry: worst relative difference {worst:.2e}')
