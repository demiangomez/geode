"""Offline reimplementation of the stacker's SW interpolation (+ compensator, + Okada penalty)
and the alternatives under study, on the dumped constraint data."""
import sys, pickle
import numpy as np
sys.path.insert(0, '/home/demian/geode')
from scipy.linalg import block_diag
from geode.Utils import azimuthal_equidistant
from geode.elasticity.elastic_interpolation import get_qpw, get_radius, spline2dgreen
from geode.pyOkada import okada

DUMP = '/tmp/claude-1001/-home-demian-geode/595ab006-b251-4fad-9c41-036180b962ab/scratchpad/okada/dump.pkl'
COMP = 1.5   # SWOkada.COMPENSATOR_DISTANCE


def load():
    d = pickle.load(open(DUMP, 'rb'))
    return d['records'], d['meta']


def local_reg(x, y):
    if len(x) < 2:
        return 8.0
    r, _, _ = get_radius(np.column_stack([x, y]), np.column_stack([x, y]))
    np.fill_diagonal(r, np.inf)
    return max(8.0, float(np.median(r.min(axis=1))) * 0.5)


def forward(src_x, src_y, tgt_x, tgt_y, reg, p_tens, nu):
    q, pp, w = get_qpw(np.column_stack([src_x, src_y]), np.column_stack([tgt_x, tgt_y]), reg, nu)
    ah = np.vstack((np.hstack((q, w)), np.hstack((w, pp))))
    av = spline2dgreen(np.abs((tgt_x[:, None] - src_x) + 1j * (tgt_y[:, None] - src_y)), p_tens)
    return ah, av


# ---------------------------------------------------------------- Okada dislocation responses
def fault_frame(strike):
    s, c = np.sin(np.deg2rad(90 - strike)), np.cos(np.deg2rad(90 - strike))
    return np.array([[c, s], [-s, c]])


def patch_grid(along_strike, down_dip, n_s, n_d):
    """Regular n_s x n_d grid over the fault, centred on the hypocentre. Returns centres
    (along strike, up-dip offset from hypocentre) and half sizes."""
    Le = np.linspace(-along_strike / 2, along_strike / 2, n_s + 1)
    We = np.linspace(-down_dip / 2, down_dip / 2, n_d + 1)
    ls = (Le[:-1] + Le[1:]) / 2
    ws = (We[:-1] + We[1:]) / 2
    gs, gw = np.meshgrid(ls, ws)
    return gs.ravel(), gw.ravel(), (Le[1] - Le[0]) / 2, (We[1] - We[0]) / 2


def okada_matrix(x, y, depth, strike, dip, patches, nu, fix_depth=False, min_top=1.0):
    """(3M, 2P) displacement [E;N;U] at (x, y) (epicentre frame, km) per unit strike- and
    dip-slip on each patch. fix_depth: shift the whole fault down so its top is at least
    min_top km below the surface (the stacker's Okada call does not)."""
    gs, gw, hl, hw = patches
    R = fault_frame(strike)
    T = R @ np.vstack([x, y])
    tx, ty = T[0], T[1]
    sd, cd = np.sin(np.deg2rad(dip)), np.cos(np.deg2rad(dip))
    dep = depth
    if fix_depth:
        top = depth - (gw.max() + hw) * sd           # W is positive up-dip
        if top < min_top:
            dep = depth + (min_top - top)
    M, P = len(x), len(gs)
    G = np.zeros((3 * M, 2 * P))
    for i in range(P):
        L1, L2 = gs[i] - hl, gs[i] + hl
        W1, W2 = gw[i] - hw, gw[i] + hw
        for k, (b1, b2) in enumerate(((1, 0), (0, 1))):
            ux, uy, uz = okada(nu, tx, ty, dep, L1, L2, W1, W2, sd, cd, b1, b2, 0)
            # back to geographic E, N
            e = R[0, 0] * ux + R[1, 0] * uy
            n = R[0, 1] * ux + R[1, 1] * uy
            G[:M, 2 * i + k] = e
            G[M:2 * M, 2 * i + k] = n
            G[2 * M:, 2 * i + k] = uz
    return G


def laplacian(n_s, n_d):
    """2-D second-difference operator over the patch grid, applied to each slip component."""
    P = n_s * n_d
    L = np.zeros((P, P))
    for j in range(n_d):
        for i in range(n_s):
            p = j * n_s + i
            nb = [(i - 1, j), (i + 1, j), (i, j - 1), (i, j + 1)]
            nb = [(a, b) for a, b in nb if 0 <= a < n_s and 0 <= b < n_d]
            L[p, p] = -len(nb)
            for a, b in nb:
                L[p, b * n_s + a] = 1
    return np.kron(L, np.eye(2))


# ---------------------------------------------------------------- the stacker's own operator
def stacker_annihilator_penalty(rec, ah, av, x, y, hw, vw, nu, fix_depth=False):
    """P_h, P_z exactly as fault_geometry._compute_sw_okada_system builds them (force_balance=False)."""
    N = len(x)
    strike = rec['strike'][rec['plane']]; dip = rec['dip'][rec['plane']]
    def grid_for(n):
        ps = max(1, int(np.floor(np.sqrt(n))))
        return patch_grid(rec['along_strike'], rec['down_dip'], ps, ps)
    Gh = okada_matrix(x, y, rec['depth'], strike, dip, grid_for(max(1, N // 2)), nu, fix_depth)
    Gv = okada_matrix(x, y, rec['depth'], strike, dip, grid_for(max(1, N // 4)), nu, fix_depth)
    D_ok = Gh[:2 * N]
    D_oz = Gv[2 * N:]
    for D in (D_ok, D_oz):
        nrm = np.linalg.norm(D, axis=0); nrm[nrm == 0] = 1; D /= nrm
    Pok = np.eye(2 * N) - D_ok @ np.linalg.pinv(D_ok)
    Poz = np.eye(N) - D_oz @ np.linalg.pinv(D_oz)
    t_ah = np.linalg.norm(ah.T @ ah, 'fro'); t_pok = np.linalg.norm(ah.T @ Pok @ ah, 'fro')
    t_av = np.linalg.norm(av.T @ av, 'fro'); t_poz = np.linalg.norm(av.T @ Poz @ av, 'fro')
    P_h = hw * t_ah / max(t_pok, 1e-10) * ah.T @ Pok @ ah
    P_z = vw * t_av / max(t_poz, 1e-10) * av.T @ Poz @ av
    return P_h, P_z


def sw_predict(rec, meta, src_idx, tgt_x, tgt_y, values, hw=0.0, vw=0.0, fix_depth=False):
    """Predict [E, N, U] at targets from the stations src_idx with the stacker's operator:
    SW horizontal + spline vertical, net-force compensator when >= 2 sources, Okada
    annihilator penalty at (hw, vw). values: (3, n_src). Returns (3, M)."""
    nu = meta['poisson']
    stns = rec['stations']
    lon = np.array([stns[i]['lon'] for i in src_idx]); lat = np.array([stns[i]['lat'] for i in src_idx])
    x, y = azimuthal_equidistant(np.array(rec['lon']), np.array(rec['lat']), lon, lat)
    N = len(x)
    reg = local_reg(x, y)
    p_tens = rec['p_tens']
    ah0, av0 = forward(x, y, x, y, reg, p_tens, nu)
    if hw or vw:
        P_h, P_z = stacker_annihilator_penalty(rec, ah0, av0, x, y, hw, vw, nu, fix_depth)
    else:
        P_h, P_z = np.zeros((2 * N, 2 * N)), np.zeros((N, N))
    p = block_diag(P_h, P_z)
    S = N
    src_x, src_y = x, y
    if N >= 2:
        R = max(float(np.hypot(x, y).max()), float(np.hypot(tgt_x, tgt_y).max()))
        if R > 0:
            src_x = np.r_[x, x.mean() + COMP * R]; src_y = np.r_[y, y.mean()]; S = N + 1
    ah, av = forward(src_x, src_y, x, y, reg, p_tens, nu)
    a = block_diag(ah, av)
    if S > N:
        pad = np.zeros((3 * S, 3 * S))
        for bi in range(3):
            for bj in range(3):
                pad[bi * S:bi * S + N, bj * S:bj * S + N] = p[bi * N:(bi + 1) * N, bj * N:(bj + 1) * N]
        ata = a.T @ a + pad
        bal = np.zeros((3, 3 * S)); bal[0, :S] = 1; bal[1, S:2 * S] = 1; bal[2, 2 * S:] = 1
        mu = np.linalg.norm(a, 'fro') / np.sqrt(3 * S)
        ata = ata + mu ** 2 * bal.T @ bal
    else:
        ata = a.T @ a + p
    a_dag, _, _, _ = np.linalg.lstsq(ata, a.T, rcond=None)
    obs = np.concatenate([values[0], values[1], values[2]])
    f = a_dag @ obs
    tah, tav = forward(src_x, src_y, np.atleast_1d(tgt_x), np.atleast_1d(tgt_y), reg, p_tens, nu)
    M = len(np.atleast_1d(tgt_x))
    uh = tah @ f[:2 * S]; uv = tav @ f[2 * S:]
    return np.vstack([uh[:M], uh[M:], uv])


def xy(rec, idx):
    stns = rec['stations']
    lon = np.array([stns[i]['lon'] for i in idx]); lat = np.array([stns[i]['lat'] for i in idx])
    return azimuthal_equidistant(np.array(rec['lon']), np.array(rec['lat']), lon, lat)


def dedup(rec, idx, tol_km=0.01):
    """Drop co-located sources (as sparse.dedup_colocated_stations does), keeping the first."""
    x, y = xy(rec, idx)
    keep = []
    for k in range(len(idx)):
        if all(np.hypot(x[k] - x[j], y[k] - y[j]) > tol_km for j in keep):
            keep.append(k)
    return [idx[k] for k in keep]
