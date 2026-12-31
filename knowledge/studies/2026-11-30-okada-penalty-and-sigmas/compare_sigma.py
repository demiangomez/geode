import pickle, sys, numpy as np, collections
base = pickle.load(open('sigma_base.pkl', 'rb'))
budget = {(r['kind'], r['event']): r for r in pickle.load(open('sigma_budget.pkl', 'rb'))}


def tie_table(o, kind):
    out = []
    for (k, ev), t in o['ties'].items():
        if k != kind or not t['res']:
            continue
        r = np.array([[a[1], a[2], a[3]] for a in t['res']]) * 1e3
        det = np.array([a[4] for a in t['res']])
        h = lambda m: np.sqrt(np.mean(r[m, :2] ** 2)) if m.any() else np.nan
        u = lambda m: np.sqrt(np.mean(r[m, 2] ** 2)) if m.any() else np.nan
        out.append((ev, det.sum(), (~det).sum(), h(det), h(~det), u(det), u(~det), t['h_sigma'] * 1e3, t['v_sigma'] * 1e3))
    return out


for tag in sys.argv[1:]:
    o = pickle.load(open(f'sigma_{tag}.pkl', 'rb'))
    print(f"\n===== {tag}: sqrt(VUW) {base['vuw']:.5f} -> {o['vuw']:.5f}; cumulative steps > 10 mm "
          f"{int((base['jumps'] > 10).sum())} -> {int((o['jumps'] > 10).sum())} (max {base['jumps'].max():.1f} -> {o['jumps'].max():.1f}); "
          f"stations > 5 mm from the cumulative field {sum(v > 5 for v in base['mis'].values())} -> {sum(v > 5 for v in o['mis'].values())}")
    by = collections.defaultdict(list)
    for k, v in o['params'].items():
        d = (v - base['params'][k]) * 1e3
        s0 = base['sigmas'][k] * 1e3; s1 = o['sigmas'][k] * 1e3
        by[k[-1]].append((np.hypot(d[0], d[1]), abs(d[2]), np.hypot(s1[0], s1[1]) / np.hypot(s0[0], s0[1]), k))
    for kind in ('velocity', 'co', 'post'):
        a = np.array([x[0] for x in by[kind]]); u = np.array([x[1] for x in by[kind]]); rs = np.array([x[2] for x in by[kind]])
        unit = 'mm/yr' if kind == 'velocity' else 'mm'
        top = sorted(by[kind], key=lambda x: -x[0])[:5]
        print(f"  {kind:8s} change: H median {np.median(a):.2f} max {a.max():.2f} {unit}; U median {np.median(u):.2f} max {u.max():.2f}; "
              f"formal H sigma ratio median {np.median(rs):.2f} max {rs.max():.2f}")
        print('        largest: ' + ', '.join(f"{'/'.join(x[3][:-1])} {x[0]:.1f}" for x in top))
    # cumulative-field steps: where are the new ones?
    big = o['jumps'] > 10
    print(f"  steps > 10 mm: {big.sum()}")
    # tie residuals per field
    for kind in ('postseismic', 'coseismic'):
        print(f"  {kind} ties: rms residual [mm], determining sources | tie-only targets ; sigma  (base in brackets)")
        b = {r[0]: r for r in tie_table(base, kind)}
        for r in tie_table(o, kind):
            r0 = b[r[0]]
            if r[7] == r0[7] and r[8] == r0[8] and kind == 'coseismic' and tag != 'co_ml':
                continue
            print(f"    {r[0]:12s} n={r[1]:2d}|{r[2]:2d}  H {r[3]:5.1f} [{r0[3]:5.1f}] | {r[4]:5.1f} [{r0[4]:5.1f}]   "
                  f"U {r[5]:5.1f} [{r0[5]:5.1f}] | {r[6]:5.1f} [{r0[6]:5.1f}]   sigma {r[7]:4.1f}/{r[8]:4.1f} [{r0[7]:4.1f}/{r0[8]:4.1f}]")
    # drawn fields: largest change
    fch = []
    for k, f in o['fields'].items():
        if k in base['fields'] and f.shape == base['fields'][k].shape:
            fch.append((np.nanmax(np.hypot(*(f[:2] - base['fields'][k][:2]))) * 1e3, k))
    fch.sort(reverse=True)
    print('  largest drawn-field change: ' + ', '.join(f'{k[0]} {k[1][:4].lower()} {v:.1f} mm' for v, k in fch[:6]))
    mis = sorted(((v, s) for s, v in o['mis'].items() if v > 5), reverse=True)
    print('  stations > 5 mm off: ' + ', '.join(f"{s} {v:.1f} [{base['mis'][s]:.1f}]" for v, s in mis))
