"""
Unit tests for which stations may act as co/postseismic interpolation sources, and for
the nodal plane selection that uses them.

Tests cover:
- roles.own_sigmas: the station's own-data sigma, infinite in the null space of its own
    normal equations (two steps in one gap), independent of the station's weight scale
- roles.determined and Station.determines
- FaultGeometry.reference_depth: a fault never reaches above _MIN_TOP_DEPTH
- FaultGeometry.determine_plane: picks the plane the offsets were generated on, and a
    station with a large own-data sigma cannot flip that choice
"""

import numpy as np
import pytest

from geode.etm.stacker.constraints import roles
from geode.etm.stacker.constraints import fault_geometry as fg_module
from geode.etm.stacker.constraints.fault_geometry import FaultGeometry
from geode.etm.stacker.data_classes import Station


def _neq(design, sigma=0.002, weight_scale=1.0):
    """A stand-in for NormalEquations: the same N on all three components."""
    n = design.T @ design / sigma ** 2 * weight_scale
    return type('NEQ', (), {'neq': [n, n.copy(), n.copy()], 'parameter_count': design.shape[1],
                            'weight_scale': weight_scale})()


def _design(t, steps):
    cols = [np.ones_like(t), t - t[0]] + [(t >= s).astype(float) for s in steps]
    return np.column_stack(cols)


def _with_gap(t0=2010.0, t1=2020.0, gap=(2014.9, 2015.6)):
    t = t0 + np.arange(int((t1 - t0) * 365.25)) / 365.25
    return t[(t < gap[0]) | (t > gap[1])]


class TestOwnSigmas:

    def test_determined_column_matches_the_inverse(self):
        t = _with_gap()
        a = _design(t, [2015.0])
        stn = type('S', (), {'normal_equations': _neq(a)})()
        sig = roles.own_sigmas(stn)
        expected = np.sqrt(np.diag(np.linalg.inv(a.T @ a / 0.002 ** 2)))
        np.testing.assert_allclose(sig[0], expected, rtol=1e-8)
        assert sig.shape == (3, a.shape[1])

    def test_two_steps_in_one_gap_are_undetermined(self):
        """A coseismic step and an equipment step both inside the same gap are the same
        column over the station's epochs: neither has an own-data estimate."""
        t = _with_gap()
        a = _design(t, [2015.0, 2015.3])
        stn = type('S', (), {'normal_equations': _neq(a)})()
        sig = roles.own_sigmas(stn)
        assert np.all(np.isinf(sig[:, 2:]))
        assert np.all(np.isfinite(sig[:, :2]))

    def test_weight_scale_is_divided_out(self):
        """The stack's relative station weight is not the data's uncertainty."""
        t = _with_gap()
        a = _design(t, [2015.0])
        s1 = roles.own_sigmas(type('S', (), {'normal_equations': _neq(a)})())
        s100 = roles.own_sigmas(type('S', (), {'normal_equations': _neq(a, weight_scale=100.)})())
        np.testing.assert_allclose(s1, s100, rtol=1e-8)


class TestDetermined:

    def test_limit_is_on_the_larger_horizontal(self):
        assert roles.determined(np.array([0.039, 0.010, 0.100]), 0.04)
        assert not roles.determined(np.array([0.010, 0.041, 0.010]), 0.04)

    def test_infinite_or_missing_is_undetermined(self):
        assert not roles.determined(np.array([0.001, 0.001, np.inf]), 0.04)
        assert not roles.determined(None, 0.04)

    def test_station_determines(self):
        stn = Station('tst', 'aaaa', 0., 0.)
        stn.undetermined = {('ev1', None), ('ev2', 0.5)}
        assert not stn.determines('ev1')
        assert stn.determines('ev1', 0.5)
        assert not stn.determines('ev2', 0.5)
        assert stn.determines('ev2')


def _geometry(depth=20.6, magnitude=7.8, strike=(183., 26.), dip=(75., 16.), rake=(83., 113.)):
    """A FaultGeometry without its constructor (which needs a stack)."""
    ev = type('EV', (), {'id': 'synthetic', 'lon': -80.0, 'lat': 0.3, 'depth': depth,
                         'magnitude': magnitude, 'strike': list(strike), 'dip': list(dip),
                         'rake': list(rake)})()
    g = FaultGeometry.__new__(FaultGeometry)
    g.event = ev
    g.along_strike = 10. ** (-3.22 + 0.69 * magnitude) * 1.2
    g.down_dip = 10. ** (-1.01 + 0.32 * magnitude) * 1.6
    g.plane = None
    return g


class TestReferenceDepth:

    def test_steep_shallow_plane_is_lowered_to_the_minimum_top(self):
        g = _geometry()
        ref = g.reference_depth(75.)
        top = ref - g.down_dip / 2 * np.sin(np.deg2rad(75.))
        assert ref > g.event.depth
        assert top == pytest.approx(fg_module._MIN_TOP_DEPTH)

    def test_buried_plane_is_unchanged(self):
        g = _geometry()
        assert g.reference_depth(16.) == pytest.approx(g.event.depth)


class _Jump:
    def __init__(self, e, n, u):
        self.p = type('P', (), {'params': [[n], [e], [u]]})()

    def get_jump_col(self):
        return 0


def _stations(g, plane, sigma, rng):
    """Stations around the fault with the offsets of a cosine-tapered slip distribution
    on `plane`, on a 4x4 grid rather than the one determine_plane fits."""
    from geode.Utils import azimuthal_equidistant
    lon = g.event.lon + rng.uniform(-1.2, 1.2, 14)
    lat = g.event.lat + rng.uniform(-1.2, 1.2, 14)
    x, y = azimuthal_equidistant(np.array(g.event.lon), np.array(g.event.lat), lon, lat)
    strike, dip, rake = g.event.strike[plane], g.event.dip[plane], g.event.rake[plane]
    R = np.array([[np.cos(np.deg2rad(90 - strike)), np.sin(np.deg2rad(90 - strike))],
                  [-np.sin(np.deg2rad(90 - strike)), np.cos(np.deg2rad(90 - strike))]])
    tx, ty = R @ np.array([x, y])
    patches = g._build_patch_grid(16, verbose=False)
    d = g._rotate_okada_horizontal(g._compute_okada_horizontal(tx, ty, dip, 0.5, patches=patches),
                                   R, len(lon))
    taper = np.cos(patches.grid_ss / g.along_strike * np.pi) * np.cos(patches.grid_dd / g.down_dip * np.pi)
    slip = np.zeros(2 * patches.n_patches)
    slip[0::2] = 3.0 * taper * np.sin(np.deg2rad(rake))   # dip-slip
    slip[1::2] = 3.0 * taper * np.cos(np.deg2rad(rake))   # strike-slip
    off = d @ slip
    n = len(lon)
    out = []
    for i in range(n):
        stn = type('STN', (), {})()
        stn.network_code, stn.station_code = 'tst', f's{i:03d}'
        stn.lon, stn.lat = lon[i], lat[i]
        jump = _Jump(off[i], off[n + i], 0.0)
        stn.etm = type('E', (), {'jump_manager': type('J', (), {
            'get_geophysical_jump': lambda _self, eid, j=jump: j})()})()
        stn._sig = np.full((3, 1), sigma)
        out.append(stn)
    return out


class TestDeterminePlane:

    @pytest.fixture(autouse=True)
    def _own_sigmas_from_station(self, monkeypatch):
        monkeypatch.setattr(roles, 'own_sigmas', lambda stn: stn._sig)

    @pytest.mark.parametrize('plane', [0, 1])
    @pytest.mark.parametrize('seed', [0, 1, 2])
    def test_picks_the_generating_plane(self, plane, seed):
        """The previous criterion, a coarse unsmoothed patch fit, failed 20-40% of these:
        it fit tapered slip on the steep plane better with the shallow one."""
        g = _geometry()
        stations = _stations(g, plane, 0.002, np.random.default_rng(seed))
        grid = type('G', (), {'poisson_ratio': 0.5})()
        assert g.determine_plane(stations, grid) == plane
        assert g.plane == plane

    def test_a_poorly_determined_station_cannot_flip_the_choice(self):
        """Unweighted, one station with a metre-level value decided the plane (ecu.qui1,
        col.popa for Pedernales). Weighted by its own-data sigma it is a whisper."""
        g = _geometry()
        rng = np.random.default_rng(3)
        stations = _stations(g, 1, 0.002, rng)
        bad = stations[0]
        bad.etm.jump_manager.get_geophysical_jump('synthetic').p.params = [[1.7], [-1.5], [0.0]]
        bad._sig = np.full((3, 1), 30.0)
        grid = type('G', (), {'poisson_ratio': 0.5})()
        assert g.determine_plane(stations, grid) == 1



class _J:
    """A stand-in jump: date, type, fit, and an event for the geophysical ones."""
    def __init__(self, fyear, jump_type, fit=True, event='ev'):
        from geode.etm.core.type_declarations import JumpType
        self.date = type('D', (), {'fyear': fyear})()
        self.p = type('P', (), {'jump_type': jump_type})()
        self.fit = fit
        self._geo = jump_type >= JumpType.COSEISMIC_JUMP_DECAY
        self.earthquake = type('EQ', (), {'id': f'{event}{fyear}'})() if self._geo else None

    def is_geophysical(self):
        return self._geo


def _gap_station(t, jumps):
    stn = type('STN', (), {})()
    stn.etm = type('ETM', (), {
        'solution_data': type('SD', (), {'time_vector': np.asarray(t, dtype=float)})(),
        'jump_manager': type('JM', (), {'jumps': jumps})()})()
    return stn


class TestStepGroups:
    """gap.step_groups: the data gaps whose coseismic offsets get a sum constraint."""

    def setup_method(self):
        from geode.etm.core.type_declarations import JumpType
        self.T = JumpType
        # epochs 2006.5-2008.7 and 2021.0-2025.4: one 12-year gap, like col.popa
        self.t = np.r_[np.arange(2006.5, 2008.7, 0.01), np.arange(2021.0, 2025.4, 0.01)]

    def test_three_events_in_one_gap_form_one_group(self):
        from geode.etm.stacker.constraints.gap import step_groups
        jumps = [_J(2007.69, self.T.COSEISMIC_ONLY), _J(2012.75, self.T.COSEISMIC_ONLY),
                 _J(2013.11, self.T.COSEISMIC_JUMP_DECAY), _J(2016.29, self.T.COSEISMIC_ONLY)]
        groups = step_groups(_gap_station(self.t, jumps))
        assert len(groups) == 1
        start, end, members = groups[0]
        assert start < 2008.7 and end == pytest.approx(2021.0)
        assert [j.date.fyear for j in members] == [2012.75, 2013.11, 2016.29]

    def test_one_event_in_a_gap_needs_none(self):
        """A single step in a gap is determined by the data on either side."""
        from geode.etm.stacker.constraints.gap import step_groups
        assert step_groups(_gap_station(self.t, [_J(2016.29, self.T.COSEISMIC_ONLY)])) == []

    def test_a_free_step_in_the_gap_makes_the_sum_uninformative(self):
        from geode.etm.stacker.constraints.gap import step_groups
        jumps = [_J(2012.75, self.T.COSEISMIC_ONLY), _J(2016.29, self.T.COSEISMIC_ONLY),
                 _J(2014.0, self.T.MECHANICAL_MANUAL)]
        assert step_groups(_gap_station(self.t, jumps)) == []

    def test_decays_and_inactive_jumps_do_not_count(self):
        """A decay-only jump has no step column; an inactive one has no column at all."""
        from geode.etm.stacker.constraints.gap import step_groups
        jumps = [_J(2012.75, self.T.COSEISMIC_ONLY), _J(2013.11, self.T.POSTSEISMIC_ONLY),
                 _J(2016.29, self.T.COSEISMIC_ONLY, fit=False)]
        assert step_groups(_gap_station(self.t, jumps)) == []


class _AJ:
    """A stand-in jump for antenna_gap_conflicts."""
    def __init__(self, fyear, jump_type, fit=True, user_action='A', event=None):
        from geode.etm.core.type_declarations import JumpType
        self.date = type('D', (), {'fyear': fyear, 'yyyyddd': lambda _s: f'{fyear:.3f}'})()
        self.p = type('P', (), {'jump_type': jump_type})()
        self.fit = fit
        self.user_action = user_action
        self.earthquake = type('EQ', (), {'id': event})() if event else None
        self._geo = jump_type >= JumpType.COSEISMIC_JUMP_DECAY

    def is_geophysical(self):
        return self._geo


def _antenna_etm(t, jumps, jump_min_days=5):
    return type('ETM', (), {
        'solution_data': type('SD', (), {'time_vector': np.asarray(t, dtype=float)})(),
        'jump_manager': type('JM', (), {'jumps': jumps})(),
        'config': type('C', (), {'modeling': type('M', (), {'jump_min_days': jump_min_days})()})()})()


class TestAntennaGapConflicts:
    """etm_builder.antenna_gap_conflicts: antenna changes inseparable from an earthquake."""

    def setup_method(self):
        from geode.etm.core.type_declarations import JumpType
        self.T = JumpType
        # daily 2006.5-2008.7 and 2021.0-2025.4, like col.popa
        self.t = np.r_[np.arange(2006.5, 2008.7, 1 / 365.25), np.arange(2021.0, 2025.4, 1 / 365.25)]

    def test_antenna_change_in_the_same_gap_as_an_event_conflicts(self):
        from geode.etm.stacker.etm_builder import antenna_gap_conflicts
        jumps = [_AJ(2016.29, self.T.COSEISMIC_JUMP_DECAY, event='us20005j32'),
                 _AJ(2018.18, self.T.MECHANICAL_ANTENNA, fit=False)]   # deactivated by prefit
        out = antenna_gap_conflicts(_antenna_etm(self.t, jumps))
        assert len(out) == 1 and out[0][2] == 0

    def test_data_between_them_separates_them(self):
        """Beyond jump_min_days epochs apart the free fit keeps both: no conflict."""
        from geode.etm.stacker.etm_builder import antenna_gap_conflicts
        jumps = [_AJ(2022.0, self.T.COSEISMIC_ONLY, event='ev'),
                 _AJ(2022.1, self.T.MECHANICAL_ANTENNA)]
        assert antenna_gap_conflicts(_antenna_etm(self.t, jumps)) == []

    def test_within_jump_min_days_epochs_conflicts(self):
        from geode.etm.stacker.etm_builder import antenna_gap_conflicts
        jumps = [_AJ(2022.0, self.T.COSEISMIC_ONLY, event='ev'),
                 _AJ(2022.0 + 3 / 365.25, self.T.MECHANICAL_ANTENNA)]
        assert len(antenna_gap_conflicts(_antenna_etm(self.t, jumps))) == 1

    def test_user_removed_antenna_change_and_decay_only_events_do_not_count(self):
        from geode.etm.stacker.etm_builder import antenna_gap_conflicts
        jumps = [_AJ(2016.29, self.T.COSEISMIC_ONLY, event='a'),
                 _AJ(2018.18, self.T.MECHANICAL_ANTENNA, fit=False, user_action='-'),
                 _AJ(2012.75, self.T.POSTSEISMIC_ONLY, event='b'),
                 _AJ(2013.5, self.T.MECHANICAL_ANTENNA)]
        out = antenna_gap_conflicts(_antenna_etm(self.t, jumps))
        # the 2013.5 antenna change shares the gap with the 2016 step: one conflict, not three
        assert [(a.date.fyear, g.earthquake.id) for a, g, _ in out] == [(2013.5, 'a')]


class TestDataRelativeConstraints:
    """least_squares.data_relative_constraints: user constraints weighed against the data."""

    def test_constraint_dominates_dense_data(self):
        """A velocity seen by thousands of epochs outweighs a 0.1 mm/yr constraint; at
        ratio 1e4 the constrained fit lands within 1e-4 of the constrained value."""
        from geode.etm.least_squares.least_squares import data_relative_constraints
        rng = np.random.default_rng(0)
        t = np.arange(0, 10, 1 / 365.25)
        a = np.column_stack([np.ones_like(t), t])
        y = 0.002 + 0.010 * t + rng.normal(0, 0.003, t.size)
        w = 1 / 0.003 ** 2
        n_data, c_data = (a.T * w) @ a, (a.T * w) @ y
        target, sigma = 0.012, 1e-4                       # stacked velocity, floored sigma
        n_c = np.zeros((2, 2)); n_c[1, 1] = 1 / sigma ** 2
        c_c = np.zeros(2); c_c[1] = target / sigma ** 2
        floored = np.linalg.solve(n_data + n_c, c_data + c_c)[1]
        n_r, c_r = data_relative_constraints(n_data, n_c, c_c, [(1, 1 / sigma ** 2, target)], 1e4)
        relative = np.linalg.solve(n_data + n_r, c_data + c_r)[1]
        assert abs(floored - target) > 1e-3               # the data win: ~2 mm/yr off
        assert abs(relative - target) < 1e-4 * abs(0.010 - target) * 2

    def test_other_entries_are_left_alone(self):
        """An internal (stabilising) constraint on another column is not re-weighted."""
        from geode.etm.least_squares.least_squares import data_relative_constraints
        n_data = np.diag([4.0, 9.0, 16.0])
        n_c = np.diag([0.0, 1.0, 5.0]); c_c = np.array([0.0, 2.0, 0.0])
        n_r, c_r = data_relative_constraints(n_data, n_c, c_c, [(1, 1.0, 2.0)], 10.0)
        assert n_r[1, 1] == pytest.approx(90.0) and c_r[1] == pytest.approx(180.0)
        assert n_r[2, 2] == 5.0 and c_r[2] == 0.0 and n_r[0, 0] == 0.0


_PARAM = """#Total number of fault_segments=     1
#Fault_segment =   1 nx(Along-strike)=  2 Dx=  5.00km ny(downdip)=  1 Dy=  5.35km
#Boundary of Fault_segment     1. EQ in cell 1,1. Lon: -80.0   Lat: 0.3
#Lon.  Lat.  Depth
      -80.0  0.30  20.0
      -80.1  0.40  20.0
      -80.0  0.30  20.0
#Lat. Lon. depth slip rake strike dip t_rup t_ris t_fal mo
  0.30 -80.00 20.0 100.0 120.0 358.0 14.0 1.0 1.0 1.0 1.0e+27
  0.35 -80.05 20.0 100.0 100.0   4.0 18.0 1.0 1.0 1.0 3.0e+27
"""


class TestFiniteFault:
    """constraints/finite_fault.py: the USGS model's plane, matched to a nodal plane."""

    def test_parse_moment_weights_and_wraps_strike(self):
        from geode.etm.stacker.constraints.finite_fault import parse_basic_inversion
        strike, dip, rake = parse_basic_inversion(_PARAM)
        assert strike == pytest.approx(2.5, abs=0.1)        # 358 and 4 average across 0
        assert dip == pytest.approx(17.0) and rake == pytest.approx(105.0, abs=0.1)

    def test_matches_the_nodal_plane_the_model_ruptured(self):
        """Pedernales: catalogue planes 183/75 and 26/16, model 29/15 -> plane 1."""
        from geode.etm.stacker.constraints.finite_fault import matching_plane
        k, angle = matching_plane([183., 26.], [75., 16.], (29., 15., 122.))
        assert k == 1 and angle < 2

    def test_dip_direction_matters(self):
        """Same strike, opposite dip direction (strike + 180) is a different plane."""
        from geode.etm.stacker.constraints.finite_fault import matching_plane
        k, angle = matching_plane([0., 180.], [30., 30.], (0., 30., 90.))
        assert k == 0 and angle < 1e-6

    def test_network_failure_falls_back_and_stops_querying(self, monkeypatch):
        from geode.etm.stacker.constraints import finite_fault
        calls = []

        def fail(url):
            calls.append(url)
            raise OSError('no network')

        monkeypatch.setattr(finite_fault, '_get', fail)
        monkeypatch.setattr(finite_fault, '_cache', {})
        monkeypatch.setattr(finite_fault, '_offline', False)
        assert finite_fault.model_plane('ev1') is None
        assert finite_fault.model_plane('ev2') is None
        assert len(calls) == 1

    def test_fault_geometry_takes_the_usgs_plane(self, monkeypatch):
        from geode.etm.stacker.constraints import finite_fault
        monkeypatch.setattr(finite_fault, 'model_plane', lambda eid: (29., 15., 122.))
        ev = type('EV', (), {'id': 'synthetic', 'lon': -80.0, 'lat': 0.3, 'depth': 20.6,
                             'magnitude': 7.8, 'strike': [183., 26.], 'dip': [75., 16.],
                             'rake': [83., 113.],
                             'date': type('D', (), {'yyyyddd': lambda _s: '2016 107'})()})()
        g = FaultGeometry(ev, [], 0.5, grid=None)
        assert g.plane == 1 and g.plane_source == 'usgs' and not g.plane_was_fit
        g = FaultGeometry(ev, [], 0.5, grid=None, usgs=False)
        assert g.plane == 0 and g.plane_source == 'default'

    def test_an_unknown_event_does_not_stop_the_queries(self, monkeypatch):
        """An HTTP error is about one event (ComCat answered); only an unreachable ComCat
        stops the session's queries."""
        import requests
        from geode.etm.stacker.constraints import finite_fault
        calls = []

        def not_found(url):
            calls.append(url)
            raise requests.exceptions.HTTPError('404')

        monkeypatch.setattr(finite_fault, '_get', not_found)
        monkeypatch.setattr(finite_fault, '_cache', {})
        monkeypatch.setattr(finite_fault, '_offline', False)
        assert finite_fault.model_plane('ev1') is None
        assert finite_fault.model_plane('ev2') is None
        assert len(calls) == 2 and not finite_fault._offline


class TestPreRecordAdmission:
    """jump_manager.admits_earthquake and the stacker's pre_record_min_magnitude."""

    def test_free_fit_default_keeps_the_m7_rule(self):
        from geode.etm.core.jump_manager import admits_earthquake
        # station 2009.05-2025.64, back-limit 1990: an M6.8 in 2007 is before the record
        assert not admits_earthquake(2007.87, 6.8, 2009.05, 2025.64, 1990.0, 7.0)
        assert admits_earthquake(2007.87, 7.1, 2009.05, 2025.64, 1990.0, 7.0)

    def test_stacker_limit_is_its_s_score_limit(self):
        """Every event the s-score scan admits (mag >= the limit) gets its column."""
        from geode.etm.core.jump_manager import admits_earthquake
        from geode.etm.stacker import etm_builder
        from geode.etm.stacker.data_classes import EtmStackerConfig
        c = EtmStackerConfig(); c.earthquake_magnitude_limit = 6.0
        m = etm_builder._stacker_signature(c)['pre_record_min_magnitude']
        assert m == 6.0
        assert admits_earthquake(2007.87, 6.8, 2009.05, 2025.64, 1990.0, m)

    def test_window_still_applies(self):
        """Not before the back-limit, never after the record ends, always inside it."""
        from geode.etm.core.jump_manager import admits_earthquake
        assert not admits_earthquake(1989.0, 8.0, 2009.05, 2025.64, 1990.0, 0.0)
        assert not admits_earthquake(2025.9, 8.0, 2009.05, 2025.64, 1990.0, 0.0)
        assert admits_earthquake(2016.29, 5.0, 2009.05, 2025.64, 1990.0, 9.0)

    def test_cached_etms_built_under_another_limit_are_not_reused(self):
        from geode.etm.stacker import etm_builder
        from geode.etm.stacker.data_classes import EtmStackerConfig
        a = EtmStackerConfig()
        sa = etm_builder._stacker_signature(a)
        assert etm_builder._signatures_equal(sa, sa)
        old = dict(sa); old.pop('pre_record_min_magnitude')   # cached under the M7 rule
        assert not etm_builder._signatures_equal(old, sa)


class TestOwnSigmaPriors:
    """roles.own_sigmas with priors: a tied column is not a free direction for its
    neighbours, and never counts for itself."""

    def _station(self):
        # col.vivi-like: data 2005.7-2008.6 and 2020-2024.3, decays of a 1991 event
        # (nearly flat over the record) and a 2004 event, tau 0.5 yr
        t = np.r_[np.arange(2005.7, 2008.6, 1 / 365.25), np.arange(2020.0, 2024.3, 1 / 365.25)]
        decay = lambda eq: np.log(1 + (t - eq) / 0.5)
        a = np.column_stack([np.ones_like(t), t - t[0], decay(1991.88), decay(2004.87)])
        return a, type('S', (), {'normal_equations': _neq(a)})()

    def test_downdate_matches_an_explicit_solve(self):
        a, stn = self._station()
        prior = np.zeros((3, 4)); prior[:, 2] = 1 / 0.003 ** 2; prior[:, 3] = 1 / 0.004 ** 2
        sig = roles.own_sigmas(stn, prior)
        n = a.T @ a / 0.002 ** 2
        for j in (2, 3):
            p = prior[0].copy(); p[j] = 0.0           # the others' priors, not its own
            expected = np.sqrt(np.linalg.inv(n + np.diag(p))[j, j])
            assert sig[0, j] == pytest.approx(expected, rel=1e-6)

    def test_tying_the_flat_column_determines_the_later_decay(self):
        a, stn = self._station()
        free = roles.own_sigmas(stn)
        prior = np.zeros((3, 4)); prior[:, 2] = 1 / 0.003 ** 2
        tied = roles.own_sigmas(stn, prior)
        assert tied[0, 3] < 0.7 * free[0, 3]        # 0.63 -> 0.35 mm here
        # the tied column's own sigma is what its data alone give it
        assert tied[0, 2] == pytest.approx(free[0, 2], rel=1e-6)



class TestPostseismicSum:
    """constraints/postseismic.PostseismicSumConstraint: which decays enter, and that its
    equations measure the rms of the combined mismatch history over the record."""

    def test_decay_column_is_the_design_column(self):
        from geode.etm.stacker.constraints.postseismic import decay_column
        t = np.array([2007.0, 2008.0, 2010.0])
        col = decay_column(t, 2007.69, 0.5)
        assert col[0] == 0.0
        assert col[2] == pytest.approx(np.log(1 + (2010.0 - 2007.69) / 0.5))

    def test_every_borrowed_modelled_decay_enters(self):
        """Every decay the station models and is not a source of enters, whatever the reason
        it is undetermined (flat before the record, started in a gap, or observed but not a
        source); a source and a decay that is not fitted do not."""
        from geode.etm.core.type_declarations import JumpType
        from geode.etm.stacker.constraints.postseismic import borrowed_decays
        # col.tuma-like: data 2006.84-2007.91, then 2014.0-2014.88, then 2017.0-2025.36
        t = np.r_[np.arange(2006.84, 2007.91, 1 / 365.25), np.arange(2014.0, 2014.88, 1 / 365.25),
                  np.arange(2017.0, 2025.36, 1 / 365.25)]

        class J:
            def __init__(self, fyear, jt, fit=True):
                self.date = type('D', (), {'fyear': fyear})()
                self.p = type('P', (), {'jump_type': jt})()
                self.fit = fit

            def get_relaxation_cols(self, relax):
                return [3]

        jumps = {'pre_record': J(1998.59, JumpType.POSTSEISMIC_ONLY),     # borrowed: enters
                 'gap': J(2010.61, JumpType.POSTSEISMIC_ONLY),            # borrowed: enters
                 'gap_source': J(2012.75, JumpType.POSTSEISMIC_ONLY),     # source: out
                 'observed': J(2019.14, JumpType.COSEISMIC_JUMP_DECAY),   # borrowed: enters
                 'step_only': J(2020.0, JumpType.COSEISMIC_ONLY),         # no decay: out
                 'dropped': J(2021.9, JumpType.POSTSEISMIC_ONLY, fit=False)}
        stn = type('S', (), {})()
        stn.etm = type('E', (), {
            'solution_data': type('SD', (), {'time_vector': t})(),
            'jump_manager': type('JM', (), {
                'get_geophysical_jump': lambda _s, eid: jumps.get(eid)})()})()
        stn.postseismic_resolved = {(k, 0.5): k == 'gap_source' for k in jumps}
        events = [type('EV', (), {'id': k, 'date': j.date})() for k, j in jumps.items()]
        got = borrowed_decays(stn, events, [0.5])
        assert [g[0] for g in got] == ['pre_record', 'gap', 'observed']

    def test_equations_measure_the_rms_of_the_mismatch_history(self):
        """sum_k (sqrt(lam_k) u_k . d)^2 = mean_t m(t)^2 with m(t) = sum_i g_i(t) d_i, and
        for nearly straight columns one direction carries almost all of it."""
        from geode.etm.stacker.constraints.postseismic import decay_column, _SUM_RCOND
        t = np.arange(2023.0, 2025.6, 1 / 365.25)
        cols = [decay_column(t, eq, 0.5) for eq in (1998.59, 2007.69, 2016.29, 2019.40)]
        g = np.column_stack([c - c.mean() for c in cols])
        gram = g.T @ g / len(t)
        w, u = np.linalg.eigh(gram)
        keep = w > _SUM_RCOND * w.max()
        d = np.array([0.001, -0.002, 0.0015, 0.003])          # amplitude - prediction [m]
        rows = np.sqrt(w[keep])[:, None] * u[:, keep].T
        assert np.sum((rows @ d) ** 2) == pytest.approx(np.mean((g @ d) ** 2), rel=1e-6)
        assert w[-1] / w.sum() > 0.99                          # the trend dominates


class TestScoreMasks:
    """pyOkada.Score: the postseismic region contains the coseismic one and follows the
    coseismic field, and the cached scores and ETMs are keyed to the mask computation."""

    def test_postseismic_region_contains_the_coseismic_one_for_a_deep_event(self):
        from geode.pyOkada import Score
        # usp000hj05: M7.1, 207 km deep, normal faulting
        sc = Score(-1.266, -77.306, 206.7, 7.1, [153.0, 307.0], [21.0, 70.0], [294.0, -99.0],
                   density=250)
        r = 1.0 + np.linspace(0, 1, 120) * 900.0
        th = np.linspace(0, 2 * np.pi, 180, endpoint=False)
        rr, tt = np.meshgrid(r, th)
        lat = -1.266 + rr * np.cos(tt) / 111.2
        lon = -77.306 + rr * np.sin(tt) / (111.2 * np.cos(np.radians(-1.266)))
        s, p = sc.score(lat.ravel(), lon.ravel())
        s = np.asarray(s).ravel() > 0
        p = np.asarray(p).ravel() > 0
        assert s.any()
        assert not np.any(s & ~p)
        # and the stored postseismic grid holds the coseismic region too
        _, i = sc.kd_c.query(np.column_stack((sc.p_mx.ravel(), sc.p_my.ravel())))
        assert not np.any(sc.c_mask.ravel()[i] & ~sc.p_mask.ravel())

    def test_postseismic_region_is_the_field_threshold_region(self):
        """The postseismic region is the POST_SEISMIC_LIMIT region of the coseismic field, on
        the coseismic region's grid; the coseismic region is the 1 mm region as it is."""
        from geode.pyOkada import Score, POST_SEISMIC_LIMIT
        sc = Score(-1.266, -77.306, 206.7, 7.1, [153.0, 307.0], [21.0, 70.0], [294.0, -99.0],
                   density=250)
        assert sc.p_mx is sc.c_mx and sc.p_my is sc.c_my
        _, _, co, _ = sc.compute_disp_field()
        _, _, post, _ = sc.compute_disp_field(limit=POST_SEISMIC_LIMIT)
        assert np.array_equal(sc.c_mask, co)
        assert np.array_equal(sc.p_mask, post)
        assert sc.p_mask.sum() > sc.c_mask.sum()

    def test_deep_event_gap_stays_outside_the_postseismic_region(self):
        """usp000hj05's region is two lobes with a near-nodal gap between them, just north
        of igs.riop. The postseismic region keeps the gap: no postseismic signal where the
        dislocation predicts less than POST_SEISMIC_LIMIT."""
        from scipy import ndimage
        from geode.pyOkada import Score
        sc = Score(-1.266, -77.306, 206.7, 7.1, [153.0, 307.0], [21.0, 70.0], [294.0, -99.0],
                   density=250)
        assert ndimage.label(sc.p_mask)[1] == 2
        assert ndimage.label(sc.c_mask)[1] == 2
        # a point in the gap, and one on either side of it
        s, p = sc.score(np.array([-1.22, -1.75, -0.60]), np.array([-78.55, -79.00, -78.40]))
        p = np.asarray(p).ravel()
        assert p[0] == 0 and p[1] > 0 and p[2] > 0

    def test_prefilter_reaches_past_the_postseismic_region(self):
        """The level-1 distance filters that pick candidate events (s_score.py, pyOkada's
        tables) use POST_SEISMIC_SEARCH_FACTOR; the region must lie inside it."""
        from geode.pyOkada import Score, POST_SEISMIC_SEARCH_FACTOR
        for args in ((-1.266, -77.306, 206.7, 7.1, [153.0, 307.0], [21.0, 70.0], [294.0, -99.0]),
                     (0.3819, -79.9218, 20.59, 7.8, [183.0, 26.0], [75.0, 16.0], [83.0, 113.0])):
            sc = Score(*args, density=250)
            reach = np.hypot(sc.p_mx, sc.p_my)[sc.p_mask].max()
            assert reach < POST_SEISMIC_SEARCH_FACTOR * sc.dmax

    def test_grid_index_finds_the_kdtree_nearest_node(self):
        """Score's nearest-node lookup on its regular grid gives the KD-tree's node (the same
        distance, so at most a different one of two equidistant nodes), also beyond the grid."""
        from scipy.spatial import KDTree
        from geode.pyOkada import Score, RegularGridIndex
        sc = Score(-1.266, -77.306, 206.7, 7.1, [153.0, 307.0], [21.0, 70.0], [294.0, -99.0],
                   density=250)
        assert isinstance(sc.kd_c, RegularGridIndex)
        r = np.abs(sc.c_mx).max() * 1.2
        pts = np.random.default_rng(0).uniform(-r, r, (20000, 2))
        dk, ik = KDTree(np.column_stack((sc.c_mx.ravel(), sc.c_my.ravel()))).query(pts)
        dg, ig = sc.kd_c.query(pts)
        assert np.array_equal(dk, dg)
        assert np.mean(ik == ig) > 0.999

    def test_kml_carries_the_mask_version(self):
        """Mask rebuilds a stored KML that lacks the current tag; the KML must carry it."""
        from datetime import datetime
        from geode.pyOkada import Score, KML_VERSION_TAG, SCORE_MASK_VERSION
        assert str(SCORE_MASK_VERSION) in KML_VERSION_TAG
        sc = Score(-1.266, -77.306, 206.7, 7.1, [153.0, 307.0], [21.0, 70.0], [294.0, -99.0],
                   event_date=datetime(2010, 8, 12, 11, 54, 15), density=250)
        for post in (False, True):
            assert KML_VERSION_TAG in sc.save_masks(include_postseismic=post)

    def test_cache_keys_change_with_the_mask_version(self, monkeypatch):
        from geode.etm.core import s_score
        from geode.etm.stacker import etm_builder
        from geode.etm.stacker.data_classes import EtmStackerConfig
        before = s_score.score_cache_hash()
        sig = etm_builder._stacker_signature(EtmStackerConfig())
        monkeypatch.setattr(s_score, 'SCORE_MASK_VERSION', s_score.SCORE_MASK_VERSION + 1)
        monkeypatch.setattr(etm_builder, 'SCORE_MASK_VERSION', etm_builder.SCORE_MASK_VERSION + 1)
        assert s_score.score_cache_hash() != before
        assert not etm_builder._signatures_equal(sig, etm_builder._stacker_signature(EtmStackerConfig()))


class TestFieldDisplayCoverage:
    """field_visualizer.coverage_mask: the display paints only where the field has values."""

    def test_gap_between_two_patches_is_not_painted(self):
        from geode.etm.visualization.field_plot.field_visualizer import coverage_mask
        g = np.arange(0, 100, 10.0)
        a = np.array([(x, y) for x in g[:4] for y in g])            # x 0-30
        b = np.array([(x, y) for x in g[7:] for y in g])            # x 70-90
        pts = np.vstack([a, b])
        xi, yi = np.meshgrid(np.arange(0, 91, 2.5), np.arange(0, 91, 2.5))
        cover = coverage_mask(pts[:, 0], pts[:, 1], xi, yi)
        assert cover[(xi <= 30) & (yi <= 90)].all()                 # inside a patch
        assert not cover[(xi >= 40) & (xi <= 60)].any()             # the gap
        assert cover[(xi == 35)].all() and not cover[(xi == 40)].any()   # under one cell of edge

    def test_outline_keeps_patches_separate_and_straightens_oblique_edges(self):
        from geode.etm.visualization.field_plot.field_visualizer import coverage_shape, shape_to_path
        # two patches on a 10-unit lattice with a 30-unit gap between them
        g = np.arange(0, 100, 10.0)
        a = np.array([(x, y) for x in g[:4] for y in g])
        b = np.array([(x, y) for x in g[7:] for y in g])
        pts = np.vstack([a, b])
        shape = coverage_shape(pts[:, 0], pts[:, 1])
        assert len(shape.geoms) == 2
        path = shape_to_path(shape)
        assert path.contains_point((15, 45)) and path.contains_point((80, 45))
        assert not path.contains_point((50, 45))
        # a band whose lower edge rises 1 in 3 across the lattice: on the grid points it is
        # a staircase of 10 steps; the outline replaces it with a straight edge (a handful of
        # vertices) that stays within a spacing of the true edge
        band = np.array([(x, y) for x in np.arange(0, 300, 10.0) for y in np.arange(0, 200, 10.0)
                         if y >= x / 3.0])
        edge = coverage_shape(band[:, 0], band[:, 1], pad=0.0)
        xy = np.asarray(edge.exterior.coords)
        assert len(xy) <= 10
        lower = xy[xy[:, 1] < xy[:, 0] / 3.0 + 10.0]
        assert np.all(np.abs(lower[:, 1] - lower[:, 0] / 3.0) <= 10.0)

    def test_outline_holes(self):
        """Holes are outside for the arrows' cell test, and the clip path winds them the
        opposite way to their exterior so the renderer leaves them unpainted."""
        from shapely.geometry import Polygon
        from geode.etm.visualization.field_plot.field_visualizer import shape_to_path, cells_inside
        ring = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)], [[(4, 4), (6, 4), (6, 6), (4, 6)]])
        assert list(cells_inside(ring, np.array([[2.0, 2.0], [5.0, 5.0]]))) == [True, False]
        path = shape_to_path(ring)
        rings = path.to_polygons(closed_only=True)
        signed = [0.5 * np.sum(r[:-1, 0] * r[1:, 1] - r[1:, 0] * r[:-1, 1]) for r in rings]
        assert signed[0] > 0 and signed[1] < 0


class TestFieldAtStation:
    """EtmStackerField.get_values_at_station: a station carrying the event gets the field
    from the operator without the region check; any other station goes through it."""

    def _setup(self):
        from geode.etm.core.type_declarations import JumpType
        from geode.etm.stacker.data_classes import EtmStackerField
        from geode.etm.stacker.types import ConstraintType
        event = type('EV', (), {'id': 'ev1', 'lon': -78.0, 'lat': -1.0})()
        # an operator with two sources and identity pseudo-inverses: the field is the
        # sources' Green's-function responses weighted by their values
        operator = dict(event_lon=-78.0, event_lat=-1.0, src_x=np.array([-50.0, 50.0]),
                        src_y=np.array([0.0, 0.0]), local_reg=8.0, p_tens=0.01,
                        poisson_ratio=0.5, a_dagger_h=np.eye(4), a_dagger_v=np.eye(2))
        masks = {'ev1': (None, None, type('M', (), {'score': lambda _s, lat, lon: (0, 0)})())}
        grids = type('G', (), {'earthquake_masks': masks,
                               'propagate_field_covariance': staticmethod(
                                   lambda ke, kn, ku, c, src: (np.zeros((3, ke.shape[0])), None))})()
        field = EtmStackerField(ConstraintType.POSTSEISMIC, grids, event=event, relaxation=0.5,
                                point_operator=operator, source_values=np.ones((3, 2)) * 1e-3)

        def station(jump_type):
            jump = type('J', (), {'fit': True, 'p': type('P', (), {'jump_type': jump_type})(),
                                  'get_relaxation_cols': lambda _s, r: [3]})()
            stn = type('S', (), {'lon': -78.3, 'lat': -1.2})()
            stn.etm = type('E', (), {'jump_manager': type('JM', (), {
                'get_geophysical_jump': lambda _s, eid: jump})()})()
            return stn
        return field, station, JumpType

    def test_carrying_station_skips_the_region_check(self):
        field, station, JumpType = self._setup()
        carrying = station(JumpType.POSTSEISMIC_ONLY)
        assert field.carried_by(carrying)
        vals, _ = field.get_values_at_station(carrying)          # the mask says outside
        assert vals is not None and np.all(np.isfinite([v[0] for v in vals]))

    def test_other_station_goes_through_the_region_check(self):
        field, station, JumpType = self._setup()
        step_only = station(JumpType.COSEISMIC_ONLY)               # no decay to carry
        assert not field.carried_by(step_only)
        assert field.get_values_at_station(step_only) == (None, None)


class TestColocatedTwin:
    """sparse.drop_colocated_with: the neighbours of a leave-one-out tie without the
    target's co-located twins (sw_okada._compute_interpolation_coefficients)."""

    @staticmethod
    def _stn(name, x, y):
        return type('S', (), {'name': name, 'projected_coords': (x, y)})()

    def test_twin_dropped_others_kept_in_order(self):
        from geode.etm.stacker.constraints.sparse import drop_colocated_with
        qui3 = self._stn('qui3', 100.0, 200.0)
        others = [self._stn('coec', 150.0, 260.0), self._stn('qui4', 100.0, 200.0),
                  self._stn('riop', 80.0, 50.0)]
        assert [s.name for s in drop_colocated_with(qui3, others)] == ['coec', 'riop']

    def test_threshold_is_the_colocation_one(self):
        from geode.etm.stacker.constraints.sparse import COLOCATION_THRESHOLD_KM, drop_colocated_with
        target = self._stn('a', 0.0, 0.0)
        near = self._stn('b', 0.5 * COLOCATION_THRESHOLD_KM, 0.0)
        apart = self._stn('c', 2.0 * COLOCATION_THRESHOLD_KM, 0.0)
        assert [s.name for s in drop_colocated_with(target, [near, apart])] == ['c']

    def test_only_twins_leaves_nothing(self):
        from geode.etm.stacker.constraints.sparse import drop_colocated_with
        target = self._stn('a', 1.0, 1.0)
        assert drop_colocated_with(target, [self._stn('b', 1.0, 1.0)]) == []


class TestZeroAnchors:
    """sw_okada.region_edge_nodes and SWOkada._station_operator (ADR-0016): the region's
    fields are exact at the stations and zero at the anchors just outside the region."""

    @staticmethod
    def _grid(n=10, spacing=25.0):
        x, y = np.meshgrid(np.arange(n) * spacing, np.arange(n) * spacing)
        return x.ravel(), y.ravel()

    def test_edge_nodes_are_the_direct_neighbours_outside(self):
        from geode.etm.stacker.constraints.sw_okada import region_edge_nodes
        x, y = self._grid()
        mask = (x >= 75) & (x <= 150) & (y >= 75) & (y <= 150)          # a 4 x 4 block
        ring = region_edge_nodes(x, y, mask)
        assert ring.size == 16                                           # 4 per side, no corners
        assert not mask[ring].any()
        d = np.hypot(x[ring][:, None] - x[mask], y[ring][:, None] - y[mask]).min(1)
        assert np.allclose(d, 25.0)

    def test_region_running_off_the_grid_has_no_anchor_there(self):
        from geode.etm.stacker.constraints.sw_okada import region_edge_nodes
        x, y = self._grid()
        mask = x <= 100                                                  # touches three grid sides
        ring = region_edge_nodes(x, y, mask)
        assert ring.size == 10 and np.allclose(x[ring], 125.0)
        assert region_edge_nodes(x, y, np.ones_like(mask)).size == 0

    def _constraint(self):
        from geode.etm.stacker.constraints.coseismic import CoseismicConstraint
        c = object.__new__(CoseismicConstraint)                          # the operator only
        c.grid = type('G', (), {'poisson_ratio': 0.5})()
        return c

    def _forward_rows(self, c, src_x, src_y, x, y, a_dagger, local_reg, p_tens):
        return c._forward(src_x, src_y, x, y, local_reg, p_tens) @ a_dagger

    def test_exact_at_stations_and_zero_at_anchors(self):
        c = self._constraint()
        stn_x, stn_y = np.array([0.0, 60.0, 20.0]), np.array([0.0, 10.0, 70.0])
        t = np.linspace(0, 2 * np.pi, 24, endpoint=False)
        anchors = (200 * np.cos(t), 200 * np.sin(t))
        n, local_reg, p_tens = 3, 8.0, 0.01
        src_x, src_y, a_dagger = c._station_operator(stn_x, stn_y, anchors, local_reg, p_tens,
                                                     np.zeros((3 * n, 3 * n)), extent=100.0)
        assert a_dagger.shape == (3 * (n + 24), 3 * n)
        at_stations = self._forward_rows(c, src_x, src_y, stn_x, stn_y, a_dagger, local_reg, p_tens)
        assert np.allclose(at_stations, np.eye(3 * n), atol=1e-6)
        at_anchors = self._forward_rows(c, src_x, src_y, *anchors, a_dagger, local_reg, p_tens)
        assert np.abs(at_anchors).max() < 1e-6

    def test_no_anchors_falls_back_to_the_compensator(self):
        c = self._constraint()
        stn_x, stn_y = np.array([0.0, 60.0, 20.0]), np.array([0.0, 10.0, 70.0])
        src_x, _, a_dagger = c._station_operator(stn_x, stn_y, (np.array([]), np.array([])), 8.0, 0.01,
                                                 np.zeros((9, 9)), extent=100.0)
        assert src_x.size == 4                                           # stations + compensator
        forces = a_dagger @ np.ones(9)                                   # any observations
        assert np.allclose([forces[:4].sum(), forces[4:8].sum(), forces[8:].sum()], 0, atol=1e-9)
