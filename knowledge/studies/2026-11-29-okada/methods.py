"""Predictors under study: predict(rec, src_idx, tgt_idx, values(3,n), sigmas(3,n)) -> (3,)."""
import numpy as np
from scipy.linalg import block_diag
from lib import (load, xy, sw_predict, okada_matrix, patch_grid, laplacian, forward, local_reg, COMP)

RECORDS, META = load()
NU = META['poisson']


def zero(rec, src, t, vals, sigs=None):
    return np.zeros(3)


def nearest(rec, src, t, vals, sigs=None):
    xs, ys = xy(rec, src); xt, yt = xy(rec, [t])
    return vals[:, int(np.argmin(np.hypot(xs - xt, ys - yt)))]


def sw(hw=0.0, vw=0.0, fix_depth=False):
    """The stacker's operator: exact SW + compensator + annihilator penalty (hw, vw)."""
    def f(rec, src, t, vals, sigs=None):
        xt, yt = xy(rec, [t])
        return sw_predict(rec, META, src, xt, yt, vals, hw, vw, fix_depth)[:, 0]
    return f


def _weights(sigs, tau):
    s2 = np.concatenate([sigs[0], sigs[1], sigs[2]]) ** 2 + tau ** 2
    return np.where(np.isfinite(s2), 1.0 / s2, 0.0)


def sw_damped(lam=0.1, tau=0.001):
    """SW + compensator, but a weighted least-squares fit with damped body forces instead of
    exact interpolation: min sum w_i (a f - d)_i^2 + lam*scale*|f|^2, sum f = 0."""
    def f(rec, src, t, vals, sigs):
        x, y = xy(rec, src); xt, yt = xy(rec, [t])
        N = len(x); reg = local_reg(x, y); p_tens = rec['p_tens']
        src_x, src_y, S = x, y, N
        if N >= 2:
            R = max(float(np.hypot(x, y).max()), float(np.hypot(xt, yt).max()))
            src_x = np.r_[x, x.mean() + COMP * R]; src_y = np.r_[y, y.mean()]; S = N + 1
        ah, av = forward(src_x, src_y, x, y, reg, p_tens, NU)
        a = block_diag(ah, av)
        w = _weights(sigs, tau)
        A = (a.T * w) @ a
        scale = np.trace(A) / A.shape[0]
        A = A + lam * scale * np.eye(A.shape[0])
        if S > N:
            bal = np.zeros((3, 3 * S)); bal[0, :S] = 1; bal[1, S:2 * S] = 1; bal[2, 2 * S:] = 1
            A = A + 1e4 * scale * bal.T @ bal
        d = np.concatenate([vals[0], vals[1], vals[2]])
        fz = np.linalg.solve(A, (a.T * w) @ d)
        tah, tav = forward(src_x, src_y, xt, yt, reg, p_tens, NU)
        uh = tah @ fz[:2 * S]; uv = tav @ fz[2 * S:]
        return np.array([uh[0], uh[1], uv[0]])
    return f


_GCACHE = {}


def _G_all(rec, k, size, n_s, n_d, fix_depth):
    """Okada responses at every station of the record, cached: (3M, 2P)."""
    key = (rec['type'], rec['event'], k, size, n_s, n_d, fix_depth)
    if key not in _GCACHE:
        strike, dip = rec['strike'][k], rec['dip'][k]
        patches = patch_grid(rec['along_strike'] * size, rec['down_dip'] * size, n_s, n_d)
        xs, ys = xy(rec, list(range(len(rec['stations']))))
        _GCACHE[key] = okada_matrix(xs, ys, rec['depth'], strike, dip, patches, NU, fix_depth)
    return _GCACHE[key]


def _rows(G, idx, M):
    idx = np.asarray(idx)
    return G[np.concatenate([idx, idx + M, idx + 2 * M])]


def slip_fit(rec, src, vals, sigs, lam, tau, n_s, n_d, size, fix_depth, plane=None, comps='huv'):
    k = rec['plane'] if plane is None else plane
    Gall = _G_all(rec, k, size, n_s, n_d, fix_depth)
    M = len(rec['stations'])
    G = _rows(Gall, src, M)
    sg = sigs.copy()
    if 'u' not in comps:
        sg[2] = np.inf
    if 'h' not in comps:
        sg[:2] = np.inf
    w = _weights(sg, tau)
    d = np.concatenate([vals[0], vals[1], vals[2]])
    GtW = G.T * w
    A = GtW @ G
    L = laplacian(n_s, n_d)
    LtL = L.T @ L
    scale = np.trace(A) / max(np.trace(LtL), 1e-30)
    A = A + lam * scale * LtL + 1e-6 * scale * np.eye(len(A))
    s = np.linalg.solve(A, GtW @ d)
    def G_at(t):
        return _rows(Gall, [t], M)
    return s, G, G_at


def rcr(lam=1.0, tau=0.001, n_s=10, n_d=5, size=1.0, fix_depth=True, residual='exact',
        comps='huv', plane=None, res_lam=0.1):
    """Okada slip mean model + interpolated residual.
    residual: 'exact' (stacker's SW), 'damped' (sw_damped), or None (Okada only)."""
    def f(rec, src, t, vals, sigs):
        s, G, G_at = slip_fit(rec, src, vals, sigs, lam, tau, n_s, n_d, size, fix_depth, plane, comps)
        xt, yt = xy(rec, [t])
        mean_t = G_at(t) @ s
        if residual is None:
            return mean_t
        n = len(src)
        res = vals - (G @ s).reshape(3, n)
        if residual == 'exact':
            return mean_t + sw_predict(rec, META, src, xt, yt, res)[:, 0]
        return mean_t + sw_damped(res_lam, tau)(rec, src, t, res, sigs)
    return f


def rcr_nested_plane(min_inner=3, **kw):
    """RCR whose nodal plane is chosen per prediction by an inner leave-one-out over the
    sources alone (never sees the target): the plane whose slip model predicts the sources
    better wins. Falls back to the stacker's plane when there are too few sources."""
    by_plane = {p: rcr(plane=p, **kw) for p in (0, 1)}
    def f(rec, src, t, vals, sigs):
        if len(src) < min_inner + 1:
            return by_plane[rec['plane']](rec, src, t, vals, sigs)
        err = {}
        for p in (0, 1):
            e = []
            for k in range(len(src)):
                keep = [j for j in range(len(src)) if j != k]
                pr = by_plane[p](rec, [src[j] for j in keep], src[k], vals[:, keep], sigs[:, keep])
                w = np.where(np.isfinite(sigs[:, k]), 1.0 / (sigs[:, k] ** 2 + 0.001 ** 2), 0.0)
                e.append(np.sum(w * (pr - vals[:, k]) ** 2))
            err[p] = np.sum(e)
        p = min(err, key=err.get)
        f.choices.append((rec['event'], p))
        return by_plane[p](rec, src, t, vals, sigs)
    f.choices = []
    return f


def auto_select(candidates, min_inner=4, tau=0.001):
    """Per prediction, pick among `candidates` (name -> predictor) by an inner leave-one-out
    over the sources only (weighted squared error); the target is never seen."""
    def f(rec, src, t, vals, sigs):
        names = list(candidates)
        if len(src) < min_inner + 1:
            choice = names[0]
        else:
            score = {}
            for n in names:
                e = 0.0
                for k in range(len(src)):
                    keep = [j for j in range(len(src)) if j != k]
                    pr = candidates[n](rec, [src[j] for j in keep], src[k], vals[:, keep], sigs[:, keep])
                    w = np.where(np.isfinite(sigs[:, k]), 1.0 / (sigs[:, k] ** 2 + tau ** 2), 0.0)
                    e += np.sum(w * (pr - vals[:, k]) ** 2)
                score[n] = e
            choice = min(score, key=score.get)
        f.choices.append((rec['type'], rec['event'], choice))
        return candidates[choice](rec, src, t, vals, sigs)
    f.choices = []
    return f
