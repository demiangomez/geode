import pickle, sys, glob, numpy as np, collections
base = pickle.load(open('solve_base.pkl', 'rb'))
tags = sys.argv[1:] or [p[6:-4] for p in sorted(glob.glob('solve_*.pkl')) if 'base' not in p]
print(f"base: sqrt(VUW) {base['vuw']:.5f}; cumulative steps > 10 mm {int((base['jumps'] > 10).sum())} (max {base['jumps'].max():.1f}); stations > 5 mm {sum(v > 5 for v in base['mis'].values())}")
for tag in tags:
    o = pickle.load(open(f'solve_{tag}.pkl', 'rb'))
    print(f"\n{tag} (co {o['co_w']:g}, post {o['post_w']:g}, rake {o['rake']}): sqrt(VUW) {o['vuw']:.5f}; cumulative steps > 10 mm "
          f"{int((o['jumps'] > 10).sum())} (max {o['jumps'].max():.1f}); stations > 5 mm from the cumulative field {sum(v > 5 for v in o['mis'].values())}")
    by = collections.defaultdict(list)
    for k, v in o['params'].items():
        d = (v - base['params'][k]) * 1e3
        kind = k[-1]
        by[kind].append((np.hypot(d[0], d[1]), abs(d[2]), k))
    for kind in ('velocity', 'co', 'post'):
        a = np.array([x[0] for x in by[kind]]); u = np.array([x[1] for x in by[kind]])
        unit = 'mm/yr' if kind == 'velocity' else 'mm'
        top = sorted(by[kind], key=lambda x: -x[0])[:4]
        print(f"   {kind:8s} change: horizontal median {np.median(a):.2f} max {a.max():.2f} {unit}; vertical median {np.median(u):.2f} max {u.max():.2f}"
              f";  largest: " + ', '.join(f"{'/'.join(x[2][:-1])} {x[0]:.1f}" for x in top))
    fch = []
    for k, f in o['fields'].items():
        if k in base['fields'] and f.shape == base['fields'][k].shape:
            fch.append((np.nanmax(np.hypot(*(f[:2] - base['fields'][k][:2]))) * 1e3, k))
    fch.sort(reverse=True)
    print('   largest drawn-field change: ' + ', '.join(f'{k[0]} {k[1][:4].lower()} {v:.1f} mm' for v, k in fch[:5]))
