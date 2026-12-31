"""Vertical velocity and its posterior sigma of the new sources, two long records and the
Brazilian pair in the three solves; reads vert.pkl from extract.py. Log: velocities.log."""
import pickle
o = pickle.load(open('vert.pkl', 'rb'))
print(f"{'station':10s} {'record':>12s}  " + '  '.join(f'{r:>16s}' for r in ['cfg U (sig)', 'fix U (sig)', 'tight U (sig)']))
for sid in ['ecu.tpec', 'ecu.foec', 'ecu.tsec', 'ecu.coec', 'ecu.qui2', 'col.tuma', 'igs.riop', 'bra.amta', 'bra.amtg']:
    s = o['cfg']['stations'][sid]
    row = f"{sid:10s} {s['t0']:.1f}-{s['t1']:.1f}  "
    for r in ['cfg', 'fix', 'tight']:
        x = o[r]['stations'][sid]
        row += f"  {x['v'][2]*1e3:+7.2f} ({x['sig'][2]*1e3:4.2f}){'*' if x['is_is'] else ' '}"
    print(row)
print('* = interseismic source; sig = posterior sigma of the joint solve (sigma0^2 scaled)')
