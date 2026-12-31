"""Leave-one-out scoring, v2: horizontal and vertical scored separately, each with its own
source set and target set chosen by own-data sigma.

mode='reliable': sources are the other constraining stations whose own estimate is
    determined (sigma below SIG_H / SIG_U); tests interpolation skill given good inputs.
mode='all': sources are all other constraining stations, sigmas passed along (inf where
    undetermined, value replaced by 0 there); tests robustness to bad inputs.
Targets: constraining stations with own sigma below the same thresholds.
predict(rec, src, t, vals(3,n), sigs(3,n)) -> (3,)."""
import numpy as np
from lib import xy, dedup

EXCLUDE_KM = 5.0
SIG_H = 0.010
SIG_U = 0.020


def _sources(rec, t, con, group, mode):
    stns = rec['stations']
    xt, yt = xy(rec, [t])
    out = []
    for j in con:
        if j == t:
            continue
        xj, yj = xy(rec, [j])
        if np.hypot(xj - xt, yj - yt)[0] <= EXCLUDE_KM:
            continue
        s = stns[j]['own_sig']
        if mode == 'reliable':
            ok = (np.all(s[:2] < SIG_H)) if group == 'h' else (s[2] < SIG_U)
            if not ok:
                continue
        out.append(j)
    return dedup(rec, out)


def run(records, predict, mode='reliable', which=('coseismic', 'postseismic'), min_sources=3):
    rows = []
    for rec in records:
        if rec['type'] not in which:
            continue
        stns = rec['stations']
        con = [i for i, s in enumerate(stns) if s['role'] == 'constraining']
        for t in con:
            s_t = stns[t]['own_sig']
            for group, comps, ok in (('h', [0, 1], np.all(s_t[:2] < SIG_H)), ('u', [2], s_t[2] < SIG_U)):
                if not ok:
                    continue
                src = _sources(rec, t, con, group, mode)
                if len(src) < min_sources:
                    continue
                vals = np.array([stns[j]['own'] for j in src]).T.copy()
                sigs = np.array([stns[j]['own_sig'] for j in src]).T.copy()
                bad = ~np.isfinite(sigs)
                vals[bad] = 0.0
                pred = np.asarray(predict(rec, src, t, vals, sigs)).ravel()
                for c in comps:
                    rows.append(dict(type=rec['type'], event=rec['event'], target=stns[t]['id'], comp=c,
                                     n_src=len(src), err=pred[c] - stns[t]['own'][c],
                                     obs=stns[t]['own'][c], sig=s_t[c]))
    return rows


def summarize(rows):
    out = {}
    for typ in ('coseismic', 'postseismic'):
        for group, comps in (('h', (0, 1)), ('u', (2,))):
            r = [x for x in rows if x['type'] == typ and x['comp'] in comps]
            if not r:
                continue
            err = np.array([x['err'] for x in r]) * 1000
            obs = np.array([x['obs'] for x in r]) * 1000
            sig = np.array([x['sig'] for x in r]) * 1000
            out[(typ, group)] = dict(n=len(r), med=float(np.median(np.abs(err))),
                                     rms=float(np.sqrt(np.mean(err ** 2))),
                                     skill=float(1 - np.sum(err ** 2) / np.sum(obs ** 2)),
                                     medz=float(np.median(np.abs(err / sig))),
                                     sig_obs=float(np.median(np.abs(obs))))
    return out


def fmt(name, s):
    parts = []
    for typ in ('coseismic', 'postseismic'):
        seg = []
        for g in ('h', 'u'):
            v = s.get((typ, g))
            if v:
                seg.append(f'{g}: med {v["med"]:6.2f} rms {v["rms"]:7.2f} skill {v["skill"]:+6.2f}')
        parts.append(f'{typ[:4]} ' + '  '.join(seg))
    return f'{name:30s} ' + ' | '.join(parts)


def header(records, mode='reliable'):
    from methods import zero
    s = summarize(run(records, zero, mode))
    return '  '.join(f'{k[0][:4]}-{k[1]} n={v["n"]} median|obs|={v["sig_obs"]:.1f}mm' for k, v in s.items())
