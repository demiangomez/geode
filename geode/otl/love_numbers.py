"""
Load Love numbers of PREM (Dziewonski and Anderson 1981), isotropic at 1 s, with the ocean replaced
by upper crust.

Static, elastic, self-gravitating, non-rotating sphere: the y-system of Takeuchi and Saito (1972),
with the static fluid core of Saito (1974). Only the span of the regular solutions matters at the
surface, so they are re-orthogonalised on the way up, which keeps any degree stable.

Run as a module to regenerate the table that LoadGreens reads:  python -m geode.otl.love_numbers
"""

import os

import numpy as np

G = 6.6743e-11
RADIUS = 6371e3
CORE = 3480e3
TABLE = os.path.join(os.path.dirname(__file__), 'data', 'PREM_load_love_numbers.txt')

# outer radius (km), then polynomials in r/6371 of density (g/cm^3), vp and vs (km/s)
PREM = (
    (1221.5, (13.0885, 0, -8.8381), (11.2622, 0, -6.3640), (3.6678, 0, -4.4475)),
    (3480.0, (12.5815, -1.2638, -3.6426, -5.5281), (11.0487, -4.0362, 4.8023, -13.5732), (0,)),
    (3630.0, (7.9565, -6.4761, 5.5283, -3.0807), (15.3891, -5.3181, 5.5242, -2.5514), (6.9254, 1.4672, -2.0834, 0.9783)),
    (5600.0, (7.9565, -6.4761, 5.5283, -3.0807), (24.9520, -40.4673, 51.4832, -26.6419),
     (11.1671, -13.7818, 17.4575, -9.2777)),
    (5701.0, (7.9565, -6.4761, 5.5283, -3.0807), (29.2766, -23.6027, 5.5242, -2.5514),
     (22.3459, -17.2473, -2.0834, 0.9783)),
    (5771.0, (5.3197, -1.4836), (19.0957, -9.8672), (9.9839, -4.9324)),
    (5971.0, (11.2494, -8.0298), (39.7027, -32.6166), (22.3512, -18.5856)),
    (6151.0, (7.1089, -3.8045), (20.3926, -12.2569), (8.9496, -4.4597)),
    (6346.6, (2.6910, 0.6924), (4.1875, 3.9382), (2.1519, 2.3481)),
    (6356.0, (2.900,), (6.800,), (3.900,)),
    (6371.0, (2.600,), (5.800,), (3.200,)),
)


def _mass_below(r):
    total, inner = 0.0, 0.0
    for outer, density, _, _ in PREM:
        top = min(r, outer * 1e3)
        for k, c in enumerate(density):
            total += 4 * np.pi * 1e3 * c / RADIUS ** k * (top ** (k + 3) - inner ** (k + 3)) / (k + 3)
        inner = top
        if r <= outer * 1e3:
            break
    return total


def _layer(r, layer):
    """density, gravity, lambda, mu inside a given layer."""
    _, density, vp, vs = PREM[layer]
    rho, vp, vs = (1e3 * np.polynomial.polynomial.polyval(r / RADIUS, c) for c in (density, vp, vs))
    return rho, G * _mass_below(r) / r ** 2, rho * (vp ** 2 - 2 * vs ** 2), rho * vs ** 2


# units that make the solution of order one: radius, surface gravity, 1e11 Pa
_g0 = G * _mass_below(RADIUS) / RADIUS ** 2
_P = 1e11


def _solid(r, layer, n):
    """d y / d ln(r), scaled: lengths in RADIUS, stresses in _P, potential in _g0 RADIUS."""
    rho, g, lam, mu = _layer(r, layer)
    x, g = r / RADIUS, g / _g0
    lam, mu = lam / _P, mu / _P
    q = rho * _g0 * RADIUS / _P                     # density
    c = 4 * np.pi * G * rho * RADIUS / _g0          # 4 pi G rho
    beta, nn = lam + 2 * mu, n * (n + 1)
    gam = mu * (3 * lam + 2 * mu) / beta
    a = np.zeros((6, 6))
    a[0, :3] = -2 * lam / beta, x / beta, lam * nn / beta
    a[1] = (4 * (gam / x - q * g), -4 * mu / beta, nn * (q * g - 2 * gam / x), nn, q * (n + 1), -q * x)
    a[2, :4] = -1, 0, 1, x / mu
    a[3, :5] = (q * g - 2 * gam / x, -lam / beta, (4 * nn * mu * (lam + mu) / beta - 2 * mu) / x, -3, -q)
    a[4] = c * x, 0, 0, 0, -(n + 1), x
    a[5] = c * (n + 1), 0, -c * nn, 0, 0, n - 1
    return a


def _fluid(r, layer, n):
    rho, g, _, _ = _layer(r, layer)
    s = 4 * np.pi * G * rho * r / g
    x = r / RADIUS
    return np.array([[s - (n + 1), x], [2 * (n - 1) * s / x, n - 1 - s]])


def _climb(y, bottom, top, n, matrix, step):
    """Integrate y (columns are solutions) from bottom to top with RK4, layer by layer in ln(r)."""
    inner = 0.0
    for layer, (outer, *_) in enumerate(PREM):
        r0, r1 = max(bottom, inner * 1e3), min(top, outer * 1e3)
        inner = outer
        if r1 <= r0:
            continue
        steps = max(4, int(np.ceil(np.log(r1 / r0) / step)))
        d = np.log(r1 / r0) / steps
        r = r0 * np.exp(d * np.arange(2 * steps + 1) / 2)
        a = [matrix(min(max(ri, r0), r1), layer, n) for ri in r]
        for i in range(steps):
            a0, a1, a2 = a[2 * i], a[2 * i + 1], a[2 * i + 2]
            k1 = a0 @ y
            k2 = a1 @ (y + d / 2 * k1)
            k3 = a1 @ (y + d / 2 * k2)
            k4 = a2 @ (y + d * k3)
            y = np.linalg.qr(y + d / 6 * (k1 + 2 * k2 + 2 * k3 + k4))[0]
    return y


def load_love(n):
    """h'_n, l'_n, k'_n for n >= 1; degree 1 in the frame of the centre of mass of the solid Earth (k'_1 = 0)."""
    step = min(0.01, 0.12 / n)
    start = RADIUS * np.exp(-42.0 / n)
    if start > CORE:
        # too deep to be felt: any vectors turn into the three growing solutions on the way up
        y = np.linalg.qr(np.random.default_rng(0).normal(size=(6, 3)))[0]
        y = _climb(y, start, RADIUS, n, _solid, step)
    else:
        f = _climb(np.array([[1.0], [2.0 * (n - 1)]]), max(start, 1e4), CORE, n, _fluid, step)[:, 0]
        rho, g, _, _ = _layer(CORE, 1)
        g /= _g0
        q, c = rho * _g0 * RADIUS / _P, 4 * np.pi * G * rho * RADIUS / _g0
        y = np.zeros((6, 3))
        y[4, 0], y[5, 0], y[1, 0] = f[0], f[1] + c / g * f[0], -q * f[0]
        y[0, 1], y[1, 1], y[5, 1] = 1, q * g, -c
        y[2, 2] = 1
        y = _climb(np.linalg.qr(y)[0], CORE, RADIUS, n, _solid, step)

    # a load whose own potential is one (in _g0 RADIUS) at the surface
    pressure = (2 * n + 1) * _g0 ** 2 / (4 * np.pi * G) / _P
    if n == 1:
        coefficients = np.linalg.solve(y[[1, 3, 4]], [-pressure, 0, 1])
    else:
        coefficients = np.linalg.solve(y[[1, 3, 5]], [-pressure, 0, 2 * n + 1])
    s = y @ coefficients
    return s[0], s[2], s[4] - 1


def main():
    from concurrent.futures import ProcessPoolExecutor

    degrees = np.unique(np.concatenate([np.arange(1, 41), np.geomspace(40, 40000, 90).round().astype(int)]))
    with ProcessPoolExecutor() as pool:
        rows = list(pool.map(load_love, degrees.tolist()))
    os.makedirs(os.path.dirname(TABLE), exist_ok=True)
    np.savetxt(TABLE, np.column_stack([degrees, rows]), fmt=['%6d'] + ['%.8e'] * 3,
               header="Load Love numbers of PREM without ocean, degree 1 in CE. geode/otl/love_numbers.py\n"
                      "n h' l' k'")


def load_table():
    """h', l', k' at every degree from 0 to 40000 (degree 0 is zero: tides carry no net mass)."""
    from scipy.interpolate import CubicSpline

    n, h, l, k = np.loadtxt(TABLE, unpack=True)
    every = np.arange(1, int(n[-1]) + 1)
    # h', n l' and n k' are the smooth quantities
    h, l, k = (CubicSpline(np.log(n), v)(np.log(every)) for v in (h, n * l, n * k))
    return tuple(np.concatenate([[0.0], v]) for v in (h, l / every, k / every))


if __name__ == '__main__':
    main()
