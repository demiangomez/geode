"""
Load Green's functions for surface displacement, from load Love numbers.

Displacement at angular distance t from a 1 kg point load (Farrell 1972, Rev. Geophys. 10, 761-797):

    u(t) = a/M sum_n h'_n P_n(cos t)          up
    v(t) = a/M sum_n l'_n dP_n(cos t)/dt      along increasing t, i.e. away from the load

h'_n and n l'_n tend to constants, so their limits are summed in closed form and only the remainder
is summed numerically. What the convolution needs is not u and v but their integral over a ring,
where the sin(t) of the area element cancels the 1/t singularity.
"""

import numpy as np

EARTH_RADIUS = 6371000.0    # m
EARTH_MASS = 5.9736e24      # kg


def displacement_greens(theta, h, l):
    """u and v in m/kg at the angular distances theta (radians, > 0)."""
    theta = np.asarray(theta, float)
    nmax = len(h) - 1
    n = np.arange(nmax + 1)
    h_inf, l_inf = h[-1], nmax * l[-1]

    dh = h - h_inf
    dl = np.zeros(nmax + 1)
    dl[1:] = l[1:] - l_inf / n[1:]

    x, s = np.cos(theta), np.sin(theta)
    p0, p1 = np.ones_like(x), x.copy()          # P_{n-1}, P_n
    u = dh[0] + dh[1] * p1
    v = dl[1] * -s
    for k in range(2, nmax + 1):
        p0, p1 = p1, ((2 * k - 1) * x * p1 - (k - 1) * p0) / k
        u += dh[k] * p1
        v += dl[k] * k * (x * p1 - p0) / s      # dP_n/dt

    half = np.sin(theta / 2)
    u += h_inf / (2 * half)
    v -= l_inf * np.cos(theta / 2) * (1 + 2 * half) / (2 * half * (1 + half))
    return u * EARTH_RADIUS / EARTH_MASS, v * EARTH_RADIUS / EARTH_MASS


class LoadGreens:
    """
    Ring integrals of the displacement Green's functions, for an elastic Earth.

    frame 'CE' refers displacements to the centre of mass of the solid Earth (BLQ 'CMC: NO', what
    GeoDE stores); 'CM' to that of the Earth and its oceans. They differ in degree 1 only
    (Blewitt 2003, JGR 108, 2103).
    """

    def __init__(self, h=None, l=None, k=None, frame='CE'):
        if h is None:
            from .love_numbers import load_table
            h, l, k = load_table()
        if frame not in ('CE', 'CM'):
            raise ValueError('frame must be CE or CM')
        h, l = np.array(h, float), np.array(l, float)
        # an isomorphic frame change adds the same alpha to 1 + k'_1, h'_1 and l'_1
        shift = (0.0 if frame == 'CE' else -1.0) - k[1]
        h[1] += shift
        l[1] += shift
        self.frame = frame

        # u sin(t) and v sin(t) are smooth in log(t); a linear tail covers the antipode
        self._t = np.unique(np.concatenate([np.geomspace(1e-7, 0.2, 1200), np.linspace(0.2, np.pi, 1800)]))
        inner = self._t[:-1]                    # sin(pi) = 0: the integrand vanishes there
        u, v = displacement_greens(inner, h, l)
        self._cu = self._cumulative(np.append(u * np.sin(inner), 0.0))
        self._cv = self._cumulative(np.append(v * np.sin(inner), 0.0))

    def _cumulative(self, f):
        t = self._t
        c = np.concatenate([[0.0], np.cumsum(0.5 * (f[1:] + f[:-1]) * np.diff(t))])
        return (c + f[0] * t[0]) * EARTH_RADIUS ** 2      # f is constant below t[0]

    def ring(self, edges):
        """
        Integrals of u and v over the rings between consecutive edges (radians), per radian of
        azimuth: metres of displacement per kg/m^2 of load.
        """
        return (np.diff(np.interp(edges, self._t, self._cu, left=0.0)),
                np.diff(np.interp(edges, self._t, self._cv, left=0.0)))
