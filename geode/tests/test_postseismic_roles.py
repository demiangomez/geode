"""
Unit tests for geode/etm/stacker/constraints/roles.py

Tests cover:
- decay_separability on in-record, pre-record and post-record events
- the degenerate inputs that must score 0 rather than 1 (too few epochs, non-positive
  relaxation, no post-event data)
- monotonicity: the further before the record an event sits, the flatter its column
- resolves(), including that a zero score never counts whatever the cutoff
- assign()'s event-level rule: distinct stations per relaxation layer against
    MIN_SOURCES, and that scores are still recorded for an unresolvable event
- own_sigmas / determined(): a parameter the station's own normal equations leave
    undetermined (two steps in one gap) never resolves and is never a source
"""

import numpy as np
import pytest

from geode.etm.stacker.constraints import roles


def _daily(start_fyear, years, step_days=1):
    """Decimal-year epochs at a fixed cadence."""
    n = int(years * 365.25 / step_days)
    return start_fyear + np.arange(n) * (step_days / 365.25)


class TestDecaySeparability:
    """decay_separability: how much of a decay column survives removing a line."""

    def test_event_inside_record_clears_the_default_cutoff(self):
        """A station straddling the event sees the onset, which no line can mimic.

        The margin is what matters, not the absolute value: a log curve is fairly
        line-like, so even a mid-span onset keeps only ~15% of its variance after a line
        is removed. That is still more than an order of magnitude above the 0.01 default
        cutoff, at every relaxation -- which is the guarantee that a transient the
        station actually observed never gets classified away.
        """
        t = _daily(2010.0, 10.0)
        for tau in (0.05, 0.5, 1.0, 5.0):
            assert roles.decay_separability(t, 2015.0, tau) > 0.1

    def test_in_record_beats_pre_record_by_an_order_of_magnitude(self):
        """The cutoff has room to sit between the two regimes rather than inside one."""
        t = _daily(2010.0, 10.0)
        inside = roles.decay_separability(t, 2015.0, 0.5)
        before = roles.decay_separability(t, 1995.0, 0.5)
        assert inside > 10 * before

    def test_event_well_before_record_is_nearly_flat(self):
        """15 years of decay before the first epoch is a line over the span."""
        t = _daily(2010.0, 10.0)
        assert roles.decay_separability(t, 1995.0, 0.5) < 0.01

    def test_separability_falls_as_the_event_recedes(self):
        """Monotone in how long before the record the event sits."""
        t = _daily(2010.0, 10.0)
        scores = [roles.decay_separability(t, eq, 0.5)
                  for eq in (2009.0, 2005.0, 2000.0, 1990.0)]
        assert scores == sorted(scores, reverse=True)
        assert scores[0] > scores[-1]

    def test_event_after_the_record_scores_zero(self):
        """No post-event epoch means the amplitude is not estimable here at all."""
        t = _daily(2010.0, 5.0)
        assert roles.decay_separability(t, 2020.0, 0.5) == 0.0

    def test_event_on_the_last_epoch_scores_zero(self):
        """One post-event epoch carries no curvature; the column is a step, not a decay."""
        t = _daily(2010.0, 5.0)
        assert roles.decay_separability(t, float(t[-1]), 0.5) == pytest.approx(0.0,
                                                                              abs=1e-9)

    def test_too_few_epochs_scores_zero(self):
        """Fewer epochs than the basis has vectors determines nothing. Must not be 1.0:
        that would let a two-epoch station define the field for everyone else."""
        assert roles.decay_separability(np.array([2010.0, 2011.0]), 2005.0, 0.5) == 0.0

    def test_non_positive_relaxation_scores_zero(self):
        """The column is undefined, so the station determines nothing."""
        t = _daily(2010.0, 10.0)
        assert roles.decay_separability(t, 2005.0, 0.0) == 0.0
        assert roles.decay_separability(t, 2005.0, -1.0) == 0.0

    def test_bounded_between_zero_and_one(self):
        t = _daily(2010.0, 12.0)
        for eq in (1992.0, 2000.0, 2011.0, 2018.0):
            for tau in (0.05, 0.5, 1.0, 5.0):
                s = roles.decay_separability(t, eq, tau)
                assert 0.0 <= s <= 1.0

    def test_insensitive_to_sampling_density(self):
        """Weekly and daily sampling of the same span describe the same column."""
        daily = roles.decay_separability(_daily(2010.0, 10.0), 2005.0, 0.5)
        weekly = roles.decay_separability(_daily(2010.0, 10.0, step_days=7), 2005.0, 0.5)
        assert daily == pytest.approx(weekly, rel=0.05)

    def test_longer_relaxation_flattens_a_pre_record_event(self):
        """For an event the station missed, a LONGER relaxation is the flatter column.

        Counter-intuitive but it falls straight out of the algebra: once dt >> tau the
        column is log(1 + dt/tau) ~= log(dt) - log(tau), so tau only shifts it and the
        shape is pure log -- maximally unlike a line. While dt is comparable to tau the
        column is still in its near-linear stretch, which a velocity term absorbs. So a
        slow decay observed late looks more like a trend than a fast one does, and it is
        the slow ones that bias velocities hardest.
        """
        t = _daily(2010.0, 10.0)
        assert (roles.decay_separability(t, 2005.0, 5.0)
                < roles.decay_separability(t, 2005.0, 0.05))


class TestResolves:
    """resolves: the cutoff comparison, including the reserved zero."""

    def test_above_cutoff(self):
        assert roles.resolves(0.5, 0.01)

    def test_below_cutoff(self):
        assert not roles.resolves(0.001, 0.01)

    def test_exactly_at_cutoff_counts(self):
        assert roles.resolves(0.01, 0.01)

    def test_zero_never_counts_even_at_zero_cutoff(self):
        """decay_separability reserves 0.0 for 'measured nothing'. A cutoff of 0 means
        'every station with post-event data counts', not 'every station'."""
        assert not roles.resolves(0.0, 0.0)
        assert roles.resolves(1e-12, 0.0)


class _FakeJump:
    def __init__(self, relaxations):
        self._relaxations = relaxations
        self.fit = True
        self.p = type('P', (), {'jump_type': None})()

    def get_relaxation_cols(self, relaxation, return_col_of_design_matrix=True):
        rel = [relaxation] if isinstance(relaxation, float) else relaxation
        return [0] if any(r in self._relaxations for r in rel) else []


class _FakeStation:
    def __init__(self, network_code, station_code, epochs, jumps):
        self.network_code = network_code
        self.station_code = station_code
        self._jumps = jumps
        dates = [type('D', (), {'fyear': float(f)})() for f in epochs]
        coords = type('C', (), {'dates': dates})()
        self.etm = type('E', (), {
            'solution_data': type('S', (), {'coordinates': coords})(),
            'jump_manager': type('J', (), {
                'get_geophysical_jump': lambda _self, eid: jumps.get(eid)})()})()


class _FakeEvent:
    def __init__(self, eid, fyear, magnitude=7.0):
        self.id = eid
        self.date = type('D', (), {'fyear': fyear})()
        self.magnitude = magnitude


class _FakeStacker:
    def __init__(self, stations, events, relaxation):
        self.stations = stations
        self.sparse_stations = []
        self.earthquakes = events
        self.config = type('C', (), {'relaxation': np.atleast_1d(relaxation)})()


def _station(code, start, years, events, relaxations=(0.5,)):
    from geode.etm.core.type_declarations import JumpType
    jumps = {}
    for e in events:
        j = _FakeJump(list(relaxations))
        j.p.jump_type = JumpType.COSEISMIC_JUMP_DECAY
        jumps[e.id] = j
    return _FakeStation('tst', code, _daily(start, years, step_days=7), jumps)


_LIMIT = 0.04


def _assign(stacker, tolerance, undetermined=()):
    """roles.assign with every scored triple determined (1 mm own sigma), except the
    station ids in `undetermined`, which get an infinite one."""
    sigmas = {key: np.full(3, np.inf if key[0] in undetermined else 0.001)
              for key in roles.score_pairs(stacker)}
    return roles.assign(stacker, tolerance, _LIMIT, sigmas)


class TestAssign:
    """assign(): per-station roles plus the event-level resolvability rule."""

    def test_two_resolving_stations_keep_the_event(self):
        ev = _FakeEvent('resolved', 2015.0)
        stns = [_station('aaaa', 2010.0, 12.0, [ev]),
                _station('bbbb', 2012.0, 10.0, [ev])]
        got, unresolvable = _assign(_FakeStacker(stns, [ev], 0.5), 0.01)
        assert unresolvable == []
        assert all(got.values())

    def test_one_resolving_station_is_not_enough(self):
        """MIN_SOURCES is 2: one resolving station leaves nothing to interpolate between."""
        ev = _FakeEvent('lonely', 2015.0)
        stns = [_station('aaaa', 2010.0, 12.0, [ev]),
                _station('bbbb', 2020.0, 5.0, [ev])]
        got, unresolvable = _assign(_FakeStacker(stns, [ev], 0.5), 0.01)
        assert unresolvable == ['lonely']
        # Roles are still assigned for a dropped event, so classify_station finds an entry
        # for every column that stays when dropping is disabled.
        assert len(got) == 2
        assert sorted(got.values()) == [False, True]

    def test_old_event_nobody_resolves_is_dropped(self):
        ev = _FakeEvent('ancient', 1992.0)
        stns = [_station('aaaa', 2010.0, 12.0, [ev]),
                _station('bbbb', 2012.0, 10.0, [ev])]
        got, unresolvable = _assign(_FakeStacker(stns, [ev], 0.5), 0.01)
        assert unresolvable == ['ancient']
        assert not any(got.values())

    def test_one_station_two_relaxations_does_not_count_twice(self):
        """A single station scored under two relaxations is still one station. Counting
        pairs rather than distinct stations let a one-station event clear MIN_SOURCES."""
        ev = _FakeEvent('single', 2015.0)
        stns = [_station('aaaa', 2010.0, 12.0, [ev], relaxations=(0.05, 1.0)),
                _station('bbbb', 2020.0, 5.0, [ev], relaxations=(0.05, 1.0))]
        stacker = _FakeStacker(stns, [ev], np.array([0.05, 1.0]))
        _, unresolvable = _assign(stacker, 0.01)
        assert unresolvable == ['single']

    def test_resolvable_on_any_layer_keeps_the_event(self):
        """The demotion removes every relaxation column at once, so an event survives
        when its strongest layer is resolvable, not only when all of them are."""
        ev = _FakeEvent('mixed', 2015.0)
        stns = [_station('aaaa', 2010.0, 12.0, [ev], relaxations=(0.05, 5.0)),
                _station('bbbb', 2011.0, 11.0, [ev], relaxations=(0.05, 5.0))]
        stacker = _FakeStacker(stns, [ev], np.array([0.05, 5.0]))
        got, unresolvable = _assign(stacker, 0.01)
        assert unresolvable == []
        assert any(got.values())

    def test_zero_tolerance_makes_every_admitted_station_a_source(self):
        ev = _FakeEvent('anything', 2015.0)
        stns = [_station('aaaa', 2010.0, 12.0, [ev]),
                _station('bbbb', 1998.0, 25.0, [ev])]
        got, unresolvable = _assign(_FakeStacker(stns, [ev], 0.5), 0.0)
        assert unresolvable == []
        assert all(got.values())

    def test_is_idempotent(self):
        """Role assignment reads only epochs and the event date, never jump_type, which
        the drop mutates -- that is what made the old decision a one-way ratchet."""
        ev = _FakeEvent('stable', 2015.0)
        stns = [_station('aaaa', 2010.0, 12.0, [ev]),
                _station('bbbb', 2012.0, 10.0, [ev])]
        stacker = _FakeStacker(stns, [ev], 0.5)
        first = _assign(stacker, 0.01)
        second = _assign(stacker, 0.01)
        assert first == second

    def test_undetermined_station_does_not_resolve(self):
        """Separability sees only a constant and a trend. A decay the station's own
        normal equations leave undetermined (collinear with another column) is not a
        source whatever its separability."""
        ev = _FakeEvent('gap', 2015.0)
        stns = [_station('aaaa', 2010.0, 12.0, [ev]),
                _station('bbbb', 2011.0, 11.0, [ev]),
                _station('cccc', 2012.0, 10.0, [ev])]
        got, unresolvable = _assign(_FakeStacker(stns, [ev], 0.5), 0.01,
                                    undetermined=('tst.cccc',))
        assert unresolvable == []
        assert got[('tst.cccc', 'gap', 0.5)] is False
        assert got[('tst.aaaa', 'gap', 0.5)] is True

    def test_undetermined_stations_do_not_count_toward_min_sources(self):
        ev = _FakeEvent('gap', 2015.0)
        stns = [_station('aaaa', 2010.0, 12.0, [ev]),
                _station('bbbb', 2011.0, 11.0, [ev])]
        _, unresolvable = _assign(_FakeStacker(stns, [ev], 0.5), 0.01,
                                  undetermined=('tst.bbbb',))
        assert unresolvable == ['gap']

    def test_separability_only_when_no_sigmas(self):
        """sigmas=None tests separability alone: the first stage of the drops, run before
        own-data sigmas mean anything (flat decays still in the design)."""
        ev = _FakeEvent('stage', 2015.0)
        stns = [_station('aaaa', 2010.0, 12.0, [ev]),
                _station('bbbb', 2011.0, 11.0, [ev])]
        got, unresolvable = roles.assign(_FakeStacker(stns, [ev], 0.5), 0.01, 0.04, None)
        assert unresolvable == [] and all(got.values())
