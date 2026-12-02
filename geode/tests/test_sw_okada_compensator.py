"""
Unit tests for SWOkada's net-force compensator placement and the zero-anchor cache.

Tests cover:
- compensator_point: the centroid of the field's sources plus COMPENSATOR_DISTANCE times
  the radius of the drawn region, the farther of the sources and the masked grid
- the grid kernels and a leave-one-out tie hand _station_operator the same point
- a single-neighbour tie gets no compensator
- the anchor cache tells apart two regions with the same node count
All built in memory: a CoseismicConstraint without its constructor, on a stand-in grid,
with the system builders it calls replaced so only the compensator's path runs.
"""

import numpy as np
import pytest

from geode.etm.stacker.constraints.coseismic import CoseismicConstraint
from geode.Utils import azimuthal_equidistant

EV_LON, EV_LAT = -80.0, 0.0


class _Station:
    def __init__(self, code, lon, lat):
        self.network_code, self.station_code = 'tst', code
        self.lon, self.lat = lon, lat
        self.projected_coords = np.array([lon * 111.0, lat * 111.0])


class _Stop(Exception):
    pass


def _grid():
    lon, lat = np.meshgrid(np.linspace(-81, -78, 7), np.linspace(-1, 2, 7))
    lon, lat = lon.ravel(), lat.ravel()
    g = type('G', (), {})()
    g.interpolation_geographic = (lon, lat)
    g.interpolation_grid = (lon * 111.0, lat * 111.0)
    g.poisson_ratio = 0.5
    return g


def _constraint(stations):
    c = CoseismicConstraint.__new__(CoseismicConstraint)
    c.event = type('Ev', (), {'id': 'ev', 'lon': EV_LON, 'lat': EV_LAT})()
    c.grid = _grid()
    c._station_list = list(stations)
    c._model_stations = list(stations)
    c.relaxation = None
    c.spline_tension = 0.1
    c.sw_okada_h_weight = c.sw_okada_v_weight = 0.0
    c.fault_geometry = type('FG', (), {
        'get_strike_dip': lambda self: (0.0, 45.0),
        '_compute_sw_okada_system': lambda self, *a, **k: (None, np.zeros((1, 1)))})()
    c._local_reg = lambda lon, lat: 10.0
    c._spline_tension_parameter = lambda mask: 0.1
    c._edge_anchors = lambda mask: (np.array([]), np.array([]))
    return c


STATIONS = [_Station('aaaa', -80.2, 0.1), _Station('bbbb', -79.5, 0.4),
            _Station('cccc', -79.9, 0.9), _Station('dddd', -79.0, 0.2)]


def test_compensator_point_uses_the_drawn_region():
    c = _constraint(STATIONS)
    mask = np.ones(49, dtype=bool)
    sx, sy = azimuthal_equidistant(np.array(EV_LON), np.array(EV_LAT),
                                   np.array([s.lon for s in STATIONS]),
                                   np.array([s.lat for s in STATIONS]))
    gx, gy = azimuthal_equidistant(np.array(EV_LON), np.array(EV_LAT),
                                   c.grid.interpolation_geographic[0],
                                   c.grid.interpolation_geographic[1])
    extent = max(np.hypot(sx, sy).max(), np.hypot(gx, gy).max())
    # the masked grid reaches farther than the stations here
    assert np.hypot(gx, gy).max() > np.hypot(sx, sy).max()
    x, y = c.compensator_point(mask)
    assert x == pytest.approx(np.mean(sx) + c.COMPENSATOR_DISTANCE * extent)
    assert y == pytest.approx(np.mean(sy))


def _captured_compensator(c, call):
    seen = {}

    def operator(stn_x, stn_y, anchors, local_reg, p_tens, p, compensator):
        seen['point'] = compensator
        raise _Stop

    c._station_operator = operator
    with pytest.raises(_Stop):
        call()
    return seen['point']


def test_ties_and_grid_place_the_compensator_at_one_point():
    c = _constraint(STATIONS)
    mask = np.ones(49, dtype=bool)
    grid_point = _captured_compensator(
        c, lambda: c._compute_grid_prediction_kernels(STATIONS, mask))
    tie_point = _captured_compensator(
        c, lambda: c._compute_interpolation_coefficients(STATIONS[0], STATIONS, mask))
    assert grid_point is not None
    assert tie_point == pytest.approx(grid_point)


def test_single_neighbour_tie_has_no_compensator():
    c = _constraint(STATIONS[:2])
    mask = np.ones(49, dtype=bool)
    assert _captured_compensator(
        c, lambda: c._compute_interpolation_coefficients(STATIONS[0], STATIONS[:2], mask)) is None


def test_anchor_cache_tells_apart_regions_of_equal_size():
    c = _constraint(STATIONS)
    del c._edge_anchors
    c._station_list = []
    first = np.zeros(49, dtype=bool)
    first[[8, 9, 15, 16]] = True
    second = np.zeros(49, dtype=bool)
    second[[32, 33, 39, 40]] = True
    a1 = c._edge_anchors(first)
    a2 = c._edge_anchors(second)
    assert np.count_nonzero(first) == np.count_nonzero(second)
    assert not np.array_equal(a1[0], a2[0])
    # and the cache still returns the stored anchors for the same region
    assert c._edge_anchors(second) is a2
