"""Does sw_predict reproduce the stacker's own leave-one-out coefficients?"""
import numpy as np
from lib import load, xy, sw_predict, dedup

records, meta = load()
worst = 0.0; n = 0
for rec in records:
    stns = rec['stations']
    by_id = {s['id']: i for i, s in enumerate(stns)}
    con = [by_id[c] for c in rec['constraining_ids'] if c in by_id]
    for sid, (ke, kn, ku) in rec['coeffs'].items():
        if sid not in by_id:
            continue
        t = by_id[sid]
        others = [j for j in con if j != t]
        if len(others) < 1:
            continue
        vals_full = np.array([stns[j]['stacked'] for j in others]).T      # (3, n_full)
        flat = np.concatenate([vals_full[0], vals_full[1], vals_full[2]])
        stacker = np.array([ke @ flat, kn @ flat, ku @ flat])
        src = dedup(rec, others)
        vals = np.array([stns[j]['stacked'] for j in src]).T
        xt, yt = xy(rec, [t])
        mine = sw_predict(rec, meta, src, xt, yt, vals)[:, 0]
        scale = max(np.abs(stacker).max(), 1e-9)
        worst = max(worst, np.abs(mine - stacker).max() / scale)
        n += 1
print(f'{n} targets over {len(records)} constraints: worst relative difference {worst:.2e}')
