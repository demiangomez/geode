"""
Unit tests for EtmStackerField.create_field on the interseismic field: co-located
stations are removed from the interpolation sources before the grid interpolant is
built, as the co/postseismic path does through model_station_list.

Tests cover:
- interpolate_field receives the deduplicated station list, with the parameters and
  covariance subset to it consistently
- kernel_columns follow the deduplicated list; constrain_stations and
  constrained_parameters stay the full list
- the representative kept for a co-located pair is the one listed first (a constraining
  station, station_list being constraining + to_constrain)
All built in memory: stand-in stations, constraint and grid.
"""

import numpy as np

from geode.etm.stacker.data_classes import EtmStackerField
from geode.etm.stacker.types import ConstraintType


class _Station:
    def __init__(self, code, xy, column):
        self.network_code, self.station_code = 'tst', code
        self.projected_coords = np.array(xy, dtype=float)
        self._column = column

    def get_velocity_column(self):
        return self._column


class _Constraint:
    constraint_type = ConstraintType.INTERSEISMIC

    def __init__(self, stations, params, covariance):
        self.station_list = stations
        self._params, self._cov = params, covariance

    def get_parameters_and_covariance(self, solution, covariance):
        return self._params, self._cov


class _Grids:
    def interpolate_field(self, stations, enu, covar, event=None):
        self.received = (list(stations), enu, covar)
        n = len(stations)
        return (np.zeros((3, 4)), np.zeros((3, 4)), np.zeros((3, 4)),
                (np.zeros((4, 2 * n)), np.zeros((4, 2 * n)), np.zeros((4, n))))


def test_colocated_station_is_not_an_interpolation_source():
    # b and b2 share a point (bit-identical coordinates); c is elsewhere
    stations = [_Station('aaaa', (0, 0), 10), _Station('bbbb', (50, 0), 20),
                _Station('cccc', (0, 80), 30), _Station('bbb2', (50, 0), 40)]
    n = len(stations)
    params = np.arange(3 * n, dtype=float).reshape(3, n)
    covariance = np.arange((3 * n) ** 2, dtype=float).reshape(3 * n, 3 * n)
    grids = _Grids()

    f = EtmStackerField.create_field(None, None, grids, _Constraint(stations, params, covariance))

    used, enu, covar = grids.received
    assert [s.station_code for s in used] == ['aaaa', 'bbbb', 'cccc']
    keep = np.array([0, 1, 2])
    np.testing.assert_array_equal(enu, params[:, keep])
    idx = np.concatenate((keep, keep + n, keep + 2 * n))
    np.testing.assert_array_equal(covar, covariance[np.ix_(idx, idx)])

    np.testing.assert_array_equal(f.kernel_columns, [10, 20, 30])
    assert f.kernels[0].shape[1] == 2 * len(f.kernel_columns)
    assert len(f.constrain_stations) == n
    np.testing.assert_array_equal(f.constrained_parameters, params)


def test_no_colocated_stations_keeps_every_source():
    stations = [_Station('aaaa', (0, 0), 1), _Station('bbbb', (50, 0), 2)]
    params = np.ones((3, 2))
    grids = _Grids()
    f = EtmStackerField.create_field(None, None, grids, _Constraint(stations, params, np.eye(6)))
    assert len(grids.received[0]) == 2
    np.testing.assert_array_equal(f.kernel_columns, [1, 2])
