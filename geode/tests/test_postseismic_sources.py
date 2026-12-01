"""
Unit tests for the sources of a postseismic field (ADR-0021).

Tests cover:
- PostseismicConstraint.field_station_list (the grid field, its covariance, the point
    operator and the sparse-station predictions) is the same list select_stations hands
    the leave-one-out ties: a decay that is determined but not separable is a target and
    not a source of either
- CoseismicConstraint.field_station_list still keeps every station whose own data
    determine its offset
- roles.own_data_sigmas puts a non-separable decay into the other parameters' sigmas
    with the non-source tie (postseismic_nonsource_h_sigma / _v_sigma), not the source
    tie, and gives a separable decay no prior
"""

import numpy as np

from geode.etm.core.type_declarations import JumpType
from geode.etm.stacker.constraints import roles
from geode.etm.stacker.constraints.coseismic import CoseismicConstraint
from geode.etm.stacker.constraints.postseismic import PostseismicConstraint

EVENT = 'us0000test'
RELAX = 0.5


class _Station:
    """The state classify_station and Station.determines read: a decay jump for EVENT,
    the role verdict and the own-data determinability."""

    def __init__(self, code, resolved, decay_determined=True, offset_determined=True):
        jump = type('Jump', (), {
            'p': type('P', (), {'jump_type': JumpType.COSEISMIC_JUMP_DECAY})(),
            'get_relaxation_cols': lambda self, relax: [7]})()
        manager = type('JM', (), {'get_geophysical_jump': lambda self, event_id: jump})()
        self.network_code, self.station_code = 'tst', code
        self.etm = type('E', (), {'jump_manager': manager})()
        self.postseismic_resolved = {(EVENT, RELAX): resolved}
        self.undetermined = set()
        if not decay_determined:
            self.undetermined.add((EVENT, RELAX))
        if not offset_determined:
            self.undetermined.add((EVENT, None))

    def determines(self, event, relaxation=None):
        event_id = getattr(event, 'id', event)
        return (event_id, None if relaxation is None else float(relaxation)) not in self.undetermined


def _stations():
    """Two sources, one determined-but-not-separable decay (a borrowed row the old
    determinability-only list kept as a field source) and one undetermined decay."""
    return [_Station('src1', True), _Station('src2', True),
            _Station('nsep', False, decay_determined=True),
            _Station('undt', False, decay_determined=False)]


def _postseismic(stations):
    c = PostseismicConstraint.__new__(PostseismicConstraint)
    c.event = type('Ev', (), {'id': EVENT})()
    c.relaxation = RELAX
    c.is_collision = False
    c._station_list = list(stations)
    return c


class TestPostseismicFieldSources:

    def test_field_sources_are_the_leave_one_out_sources(self):
        stations = _stations()
        c = _postseismic(stations)
        sources, targets = c.select_stations(stations)
        assert [s.station_code for s in c.field_station_list] == ['src1', 'src2']
        assert c.field_station_list == sources
        assert targets == stations

    def test_determined_but_not_separable_decay_is_not_a_field_source(self):
        stations = _stations()
        c = _postseismic(stations)
        nsep = stations[2]
        # the determinability test alone would admit it
        assert nsep.determines(c.event, RELAX)
        assert nsep not in c.field_station_list

    def test_station_without_a_role_is_not_a_field_source(self):
        stn = _Station('none', True)
        stn.postseismic_resolved = {}
        c = _postseismic(_stations() + [stn])
        assert stn not in c.field_station_list


class TestCoseismicFieldSourcesUnchanged:

    def test_coseismic_field_keeps_every_determined_offset(self):
        stations = [_Station('aaaa', False), _Station('bbbb', True),
                    _Station('gapp', True, offset_determined=False)]
        c = CoseismicConstraint.__new__(CoseismicConstraint)
        c.event = type('Ev', (), {'id': EVENT})()
        c.relaxation = None
        c._station_list = stations
        assert [s.station_code for s in c.field_station_list] == ['aaaa', 'bbbb']


# -- own_data_sigmas ---------------------------------------------------------------------

EARLY, LATE = 'early', 'late'
SIGMA = 0.002


class _DecayJump:
    def __init__(self, col):
        self.fit = True
        self.p = type('P', (), {'jump_type': JumpType.POSTSEISMIC_ONLY})()
        self._col = col

    def get_relaxation_cols(self, relaxation, return_col_of_design_matrix=True):
        return [self._col] if float(relaxation) == RELAX else []


def _decay(t, onset):
    col = np.zeros(t.size)
    after = t >= onset
    col[after] = np.log(1.0 + (t[after] - onset) / RELAX)
    return col


def _stacker(h_tie=0.0003, v_tie=0.0009):
    """One station, weekly 2010-2020, two decays: EARLY (1990, nearly a line over the
    record, not separable) and LATE (2015, separable). Columns: constant, trend, EARLY,
    LATE."""
    t = 2010.0 + np.arange(int(10 * 52.18)) * 7 / 365.25
    a = np.column_stack([np.ones(t.size), t - t[0], _decay(t, 1990.0), _decay(t, 2015.0)])
    n = a.T @ a / SIGMA ** 2
    neq = type('NEQ', (), {'neq': [n, n.copy(), n.copy()], 'parameter_count': 4,
                           'weight_scale': 1.0})()
    jumps = {EARLY: _DecayJump(2), LATE: _DecayJump(3)}
    dates = [type('D', (), {'fyear': float(f)})() for f in t]
    stn = type('S', (), {})()
    stn.network_code, stn.station_code = 'tst', 'aaaa'
    stn.normal_equations = neq
    stn.etm = type('E', (), {
        'solution_data': type('SD', (), {
            'coordinates': type('C', (), {'dates': dates})()})(),
        'jump_manager': type('J', (), {
            'get_geophysical_jump': lambda _self, eid: jumps.get(eid)})()})()
    events = [type('Ev', (), {'id': EARLY, 'date': type('D', (), {'fyear': 1990.0})()})(),
              type('Ev', (), {'id': LATE, 'date': type('D', (), {'fyear': 2015.0})()})()]
    config = type('Cfg', (), {
        'relaxation': np.atleast_1d(RELAX), 'postseismic_role_tolerance': 0.01,
        'postseismic_h_sigma': 0.003, 'postseismic_v_sigma': 0.009,
        'postseismic_nonsource_h_sigma': h_tie, 'postseismic_nonsource_v_sigma': v_tie})()
    stacker = type('St', (), {'stations': [stn], 'earthquakes': events, 'config': config})()
    return stacker, stn, t


def _prior(h, v, cols):
    p = np.zeros((3, 4))
    for c in cols:
        p[:, c] = 1.0 / np.array([h, h, v]) ** 2
    return p


class TestOwnDataSigmaPrior:

    def test_fixture_separability(self):
        _, _, t = _stacker()
        assert not roles.resolves(roles.decay_separability(t, 1990.0, RELAX), 0.01)
        assert roles.resolves(roles.decay_separability(t, 2015.0, RELAX), 0.01)

    def test_non_separable_decay_enters_at_the_nonsource_tie(self):
        stacker, stn, _ = _stacker()
        got = roles.own_data_sigmas(stacker)
        want = roles.own_sigmas(stn, _prior(0.0003, 0.0009, [2]))
        np.testing.assert_allclose(got[('tst.aaaa', LATE, RELAX)], want[:, 3])
        np.testing.assert_allclose(got[('tst.aaaa', EARLY, RELAX)], want[:, 2])

    def test_not_at_the_source_tie(self):
        stacker, stn, _ = _stacker()
        got = roles.own_data_sigmas(stacker)[('tst.aaaa', LATE, RELAX)]
        loose = roles.own_sigmas(stn, _prior(0.003, 0.009, [2]))[:, 3]
        # the looser prior leaves the separable decay's sigma larger
        assert np.all(loose > got)

    def test_follows_the_configured_nonsource_sigma(self):
        stacker, stn, _ = _stacker(h_tie=0.001, v_tie=0.002)
        got = roles.own_data_sigmas(stacker)[('tst.aaaa', LATE, RELAX)]
        want = roles.own_sigmas(stn, _prior(0.001, 0.002, [2]))[:, 3]
        np.testing.assert_allclose(got, want)

    def test_separable_decay_gets_no_prior(self):
        stacker, stn, _ = _stacker()
        got = roles.own_data_sigmas(stacker)[('tst.aaaa', EARLY, RELAX)]
        # a prior on LATE as well would lower EARLY's sigma
        both = roles.own_sigmas(stn, _prior(0.0003, 0.0009, [2, 3]))[:, 2]
        assert np.all(both < got)
