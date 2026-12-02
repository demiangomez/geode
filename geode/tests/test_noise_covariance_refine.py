"""
The frequency refinement of the joint harmonic fit must not move a periodic term onto a frequency the
ETM's own periodic terms absorb (surviving fraction below jhf_keep_min). Synthetic: no test vectors needed.
"""

from types import SimpleNamespace

import numpy as np

from geode.etm.least_squares.noise_covariance import EpochProjector, JointHarmonicFit, NoiseCovarianceSettings

N_DAYS = 3852
ANNUAL = 1 / 365.25


def _detector(fitter):
    """JointHarmonicFit over an evenly sampled series with an ETM of offset, rate, annual and semiannual"""
    t = np.arange(N_DAYS)
    w = 2 * np.pi * ANNUAL
    a = np.column_stack([np.ones(N_DAYS), t / 365.25, np.sin(w * t), np.sin(2 * w * t),
                         np.cos(w * t), np.cos(2 * w * t)])
    k0 = np.linalg.solve(a.T @ a, a.T)
    jhf = JointHarmonicFit.__new__(JointHarmonicFit)
    jhf.proj = EpochProjector(t, a, k0)
    jhf.st = NoiseCovarianceSettings()
    jhf.n_days = jhf.proj.n_days
    jhf.tmax = jhf.proj.tmax
    jhf.fitter = fitter
    return jhf


class _PreferAbsorbed:
    """stub fitter whose chi2 is the surviving fraction of the terms: refinement wants to move onto the annual"""
    @staticmethod
    def fit(f, c):
        return SimpleNamespace(chi2=float(np.sum(c[0])), w_p=np.ones(c.shape[1]))


def test_refine_keeps_terms_off_the_etm_frequencies():
    jhf = _detector(_PreferAbsorbed())
    # 2/3 bin from the annual: admitted (surviving fraction ~0.85), one shift away from the annual itself
    f0 = np.array([ANNUAL - (2 / 3) / N_DAYS])
    c0 = jhf.proj_cos(f0)
    assert c0[0, 0] >= jhf.st.jhf_keep_min
    assert jhf.proj_cos(f0 + (2 / 3) / N_DAYS)[0, 0] < 0.01

    f, c, _ = jhf.refine(f0, c0, [0])
    assert c[0, 0] >= jhf.st.jhf_keep_min
    assert abs(f[0] - ANNUAL) > 0.4 / N_DAYS
