"""
Unit tests for the uncertainty of an event's postseismic panel in plot_grid_result
(DiagnosticsMixin.postseismic_panel_sigma).

The panel's values are sum over the event's relaxations of log(1 + tau_max / tau) * field;
its sigma must be that same sum's, covariance between relaxations included, on the event's
postseismic mask.

Tests cover:
- the sigma matches diag(L Cov L^T) for the panel's linear map L, computed directly
- it differs from one relaxation's unscaled sigma (what the panel had shown)
- a field without kernels falls back to combining the relaxations as independent
All built in memory: stand-in fields, grid and solution covariance.
"""

import numpy as np

from geode.etm.stacker.diagnostics import DiagnosticsMixin, FieldCovariance
from geode.etm.stacker.types import ConstraintType

P = 6
MASK = np.array([False, True, True, False, True, True])
TP = 7
RELAX = np.array([0.05, 0.5, 2.0])


class _Field:
    def __init__(self, base_type, event, relaxation, columns, rng):
        n = len(columns)
        m = int(MASK.sum())
        self.base_type, self.event, self.relaxation = base_type, event, relaxation
        self.kernel_columns = np.array(columns)
        self.kernels = (rng.normal(size=(m, 2 * n)), rng.normal(size=(m, 2 * n)),
                        rng.normal(size=(m, n)))
        self.enu_sigma = np.abs(rng.normal(size=(3, m)))
        self.enu_covar = rng.normal(size=(3, m))


def _stacker(seed=0):
    rng = np.random.default_rng(seed)
    event = type('Ev', (), {'id': 'ev'})()
    stk = type('Stk', (DiagnosticsMixin,), {})()
    stk.total_parameters = TP
    a = rng.normal(size=(3 * TP, 3 * TP))
    stk.covariance = a @ a.T
    # E/N and U are uncoupled in the stacker's solution (FieldCovariance docstring)
    stk.covariance[:2 * TP, 2 * TP:] = 0
    stk.covariance[2 * TP:, :2 * TP] = 0
    stk.grids = type('G', (), {'points': P, 'earthquake_masks': {'ev': (MASK, MASK, MASK)}})()
    stk.config = type('C', (), {'relaxation': RELAX})()
    stk.fields = [_Field(ConstraintType.POSTSEISMIC, event, RELAX[0], [0, 2], rng),
                  _Field(ConstraintType.POSTSEISMIC, event, RELAX[1], [1, 2, 4], rng)]
    return stk, event


def _direct_sigma(stk):
    """diag(L Cov L^T) for E, N, U of the panel, from the kernels directly."""
    m = int(MASK.sum())
    L = np.zeros((3, m, 3 * TP))
    for f in stk.fields:
        w = np.log(1 + RELAX.max() / f.relaxation)
        ke, kn, ku = f.kernels
        c = f.kernel_columns
        n = len(c)
        L[0][:, c] += w * ke[:, :n]
        L[0][:, c + TP] += w * ke[:, n:]
        L[1][:, c] += w * kn[:, :n]
        L[1][:, c + TP] += w * kn[:, n:]
        L[2][:, c + 2 * TP] += w * ku
    return np.sqrt(np.array([np.einsum('ij,jk,ik->i', L[k], stk.covariance, L[k])
                             for k in range(3)]))


def test_panel_sigma_is_the_weighted_sum_with_cross_terms():
    stk, event = _stacker()
    sigma, cov = stk.postseismic_panel_sigma(FieldCovariance(stk, stk.fields), event)
    assert sigma.shape == (3, int(MASK.sum()))
    np.testing.assert_allclose(sigma, _direct_sigma(stk), rtol=1e-10)
    assert not np.allclose(sigma, stk.fields[0].enu_sigma)


def test_without_kernels_relaxations_are_combined_as_independent():
    stk, event = _stacker()
    stk.fields[1].kernels = None
    sigma, _ = stk.postseismic_panel_sigma(FieldCovariance(stk, stk.fields), event)
    w = [np.log(1 + RELAX.max() / f.relaxation) for f in stk.fields]
    expected = np.sqrt(sum((wi * f.enu_sigma) ** 2 for wi, f in zip(w, stk.fields)))
    np.testing.assert_allclose(sigma, expected)
