"""
Unit tests for the zero-tie fallback of BaseConstraint.collect_constraints, taken when a
constraint has fewer than two constraining stations.

Tests cover:
- a postseismic constraint with one or no source ties every station's amplitude to zero
    at BaseConstraint.zero_tie_sigma, source and non-source alike (not at the non-source
    sigma of ADR-0018)
- a coseismic constraint with one or no source writes no row for a station whose own data
    determine its offset, and the loose zero tie for one whose own data do not
- update_weights leaves a zero-tied constraint's rows at the zero-tie sigma
- a constraint with two or more sources still uses row_sigma
- EarthquakeCatalogMixin._check_all_demoted raises when role selection reports an event
    _drop_decays could not demote
"""

import numpy as np
import pytest

from geode.etm.core.type_declarations import JumpType
from geode.etm.stacker.constraints.base import BaseConstraint
from geode.etm.stacker.constraints.coseismic import CoseismicConstraint
from geode.etm.stacker.constraints.postseismic import PostseismicConstraint
from geode.etm.stacker.earthquake_catalog import EarthquakeCatalogMixin
from geode.etm.stacker.exceptions import EtmStackerException

EVENT = 'us0000test'
RELAX = 0.5
TP = 4
ZT = BaseConstraint.zero_tie_sigma


class _Station:
    """The state the row sigmas and the zero-tie branch read: a decay jump for EVENT, the
    separability verdict and the own-data determinability of the offset."""

    def __init__(self, code, resolved=None, offset_determined=True):
        jump = type('Jump', (), {
            'p': type('P', (), {'jump_type': JumpType.COSEISMIC_JUMP_DECAY})(),
            'get_relaxation_cols': lambda self, relax: [7]})()
        manager = type('JM', (), {'get_geophysical_jump': lambda self, event_id: jump})()
        self.network_code, self.station_code = 'tst', code
        self.etm = type('E', (), {'jump_manager': manager})()
        self.postseismic_resolved = {} if resolved is None else {(EVENT, RELAX): resolved}
        self.undetermined = set() if offset_determined else {(EVENT, None)}

    def determines(self, event, relaxation=None):
        event_id = getattr(event, 'id', event)
        return (event_id, None if relaxation is None else float(relaxation)) not in self.undetermined


def _wire(c, sources, targets):
    """Selection fixed to (sources, targets), an empty operator and column lookup: only the
    rows and their sigmas are under test."""
    c.event = type('Ev', (), {'id': EVENT})()
    c.equations = []
    c.is_collision = False
    c.is_zero_tied = False
    c.select_stations = lambda all_stations, **kw: (sources, targets)
    c._build_k_matrix = lambda station, constraining, grids, total: tuple(
        np.zeros((1, total * 3)) for _ in range(3))
    c._get_target_cols = lambda station, constraining: (0, None)
    c.constrain_nearby_stations = lambda all_stations, total: None
    c.short_description = lambda: 'test constraint'
    return c


def _postseismic(sources, targets):
    c = PostseismicConstraint.__new__(PostseismicConstraint)
    c.relaxation = RELAX
    c.h_sigma, c.v_sigma = 0.003, 0.009
    c.nonsource_h_sigma, c.nonsource_v_sigma = 0.0003, 0.0009
    return _wire(c, sources, targets)


def _coseismic(sources, targets):
    c = CoseismicConstraint.__new__(CoseismicConstraint)
    c.relaxation = None
    c.h_sigma, c.v_sigma = 0.020, 0.040
    return _wire(c, sources, targets)


def _sigmas(c):
    return {eq.station.station_code: eq.constraint_sigma for eq in c.equations}


class TestPostseismicZeroTie:

    @pytest.mark.parametrize('n_sources', [0, 1])
    def test_every_station_is_tied_at_the_zero_tie_sigma(self, n_sources):
        sources = [_Station('src1', True)][:n_sources]
        nonsource = [_Station('ns01', False), _Station('ns02', False)]
        c = _postseismic(sources, sources + nonsource)
        c.collect_constraints(sources + nonsource, TP, grids=None)
        assert c.is_zero_tied
        sigma = _sigmas(c)
        assert set(sigma) == {s.station_code for s in sources + nonsource}
        for value in sigma.values():
            np.testing.assert_allclose(value, [ZT, ZT, ZT])

    def test_update_weights_keeps_the_zero_tie_sigma(self):
        stations = [_Station('src1', True), _Station('ns01', False)]
        c = _postseismic(stations[:1], stations)
        c.collect_constraints(stations, TP, grids=None)
        c.update_weights(0.005, 0.015)
        for value in _sigmas(c).values():
            np.testing.assert_allclose(value, [ZT, ZT, ZT])

    def test_two_sources_still_use_row_sigma(self):
        sources = [_Station('src1', True), _Station('src2', True)]
        target = _Station('ns01', False)
        c = _postseismic(sources, sources + [target])
        c.collect_constraints(sources + [target], TP, grids=None)
        assert not c.is_zero_tied
        sigma = _sigmas(c)
        np.testing.assert_allclose(sigma['src1'], [0.003, 0.003, 0.009])
        np.testing.assert_allclose(sigma['ns01'], [0.0003, 0.0003, 0.0009])


class TestCoseismicZeroTie:

    def test_determined_offset_gets_no_row(self):
        """One source, as on the Ecuador stack's single-station events: the station's
        coseismic-only jump absorbs the step and nothing ties it."""
        stn = _Station('src1')
        c = _coseismic([stn], [stn])
        c.collect_constraints([stn], TP, grids=None)
        assert c.is_zero_tied
        assert c.equations == []

    def test_undetermined_offset_gets_the_loose_zero_tie(self):
        """No source (usc000f4ij at col.tuma on the Ecuador stack): the only row holding a
        parameter its record cannot see, at the zero-tie sigma."""
        stn = _Station('tuma', offset_determined=False)
        c = _coseismic([], [stn])
        c.collect_constraints([stn], TP, grids=None)
        assert c.is_zero_tied
        np.testing.assert_allclose(_sigmas(c)['tuma'], [ZT, ZT, ZT])

    def test_mixed_targets(self):
        src = _Station('src1')
        und = _Station('und1', offset_determined=False)
        c = _coseismic([src], [src, und])
        c.collect_constraints([src, und], TP, grids=None)
        assert set(_sigmas(c)) == {'und1'}


class TestCheckAllDemoted:

    def test_passes_when_every_event_was_demoted(self):
        EarthquakeCatalogMixin._check_all_demoted(['a', 'b'], ['a', 'b'])

    def test_raises_on_an_event_left_in_place(self):
        with pytest.raises(EtmStackerException, match='b'):
            EarthquakeCatalogMixin._check_all_demoted(['a', 'b'], ['a'])
