import pickle, sys, numpy as np
SP = sys.argv[1]
b, f = (pickle.load(open(f'{SP}/{n}.pkl', 'rb')) for n in ('base', 'fix'))
print('baseline re-run reproduces pickled roles:', b['pickled_roles'] == b['roles'])
print(f"sqrt(VUW) {b['sqrt_vuw']:.5f} -> {f['sqrt_vuw']:.5f}  dof {b['dof']} -> {f['dof']}")
print(f"interseismic sources {len(b['interseismic'])} -> {len(f['interseismic'])}; "
      f"added {sorted(set(f['interseismic']) - set(b['interseismic']))}, removed {sorted(set(b['interseismic']) - set(f['interseismic']))}")
# roles
for sid in b['roles']:
    (rb, ub), (rf, uf) = b['roles'][sid], f['roles'][sid]
    for k in sorted(set(rb) | set(rf)):
        if rb.get(k) != rf.get(k):
            print(f'  role {sid} {k}: resolved {rb.get(k)} -> {rf.get(k)}')
    for k in sorted(ub ^ uf, key=str):
        print(f'  undetermined {sid} {k}: {"removed" if k in ub else "added"}')
print('event relax collision | LOO sources b->f | field sources b->f | grid-model sources b->f | dropped from field')
fp = {(p['event'], p['relax']): p for p in f['post']}
for p in b['post']:
    q = fp[(p['event'], p['relax'])]
    nm = lambda r: '-' if r['model'] is None else len(r['model'])
    print(f"{p['event']} {p['relax']:.3f} {p['collision']} | {p['loo']}->{q['loo']} | {len(p['field'])}->{len(q['field'])} | "
          f"{nm(p)}->{nm(q)} | {sorted(set(p['field']) - set(q['field']))} {'+' + str(sorted(set(q['field']) - set(p['field']))) if set(q['field']) - set(p['field']) else ''}")
assert b['total_parameters'] == f['total_parameters']
dx = (f['x'] - b['x']) / b['sig']
i = np.unravel_index(np.nanargmax(np.abs(dx)), dx.shape)
lab = b['labels'][i[1]]
print(f"largest parameter change {dx[i]:+.3f} sigma ({(f['x'] - b['x'])[i] * 1e3:+.3f} mm), {lab} comp {'ENU'[i[0]]}; "
      f"above 0.1 sigma: {int(np.sum(np.abs(dx) > 0.1))} of {dx.size}")
order = np.argsort(-np.abs(dx), axis=None)[:8]
for o in order:
    c, j = np.unravel_index(o, dx.shape)
    print(f"   {b['labels'][j]} {'ENU'[c]} {dx[c, j]:+.3f} sigma {(f['x'] - b['x'])[c, j] * 1e3:+.3f} mm")
