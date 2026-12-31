"""
Unit tests for the sigma of PostseismicConstraint's rows (ADR-0018).

Tests cover:
- PostseismicConstraint.row_sigma: postseismic_h_sigma / _v_sigma for a station whose own
    data determine its decay amplitude (a source), the non-source sigma for one that does
    not, and the non-source sigma for a station with no separability on record
- a constraint object without the non-source attributes (what unpickling a session saved
    before they existed gives) falls back to the configured default; built in memory
- BaseDataClass accepts a declared field the instance's captured attribute set predates
- BaseConstraint.collect_constraints gives each row its station's sigma, and
    update_weights changes the source rows only
- a ConstraintRegistry pickled with the removed postseismic sum constraint (ADR-0019)
    unpickles without it; built in memory
"""

import numpy as np
import pytest

from geode.etm.core.type_declarations import JumpType
from geode.etm.stacker.constraints.postseismic import PostseismicConstraint
from geode.etm.stacker.data_classes import EtmStackerConfig

EVENT = 'us0000test'
RELAX = 0.5
H, V = 0.003, 0.009
NH, NV = 0.0003, 0.0009


def _station(code, resolved=None):
    """A station with a decay for EVENT; `resolved` is its separability verdict (None: no
    entry on record)."""
    jump = type('Jump', (), {'p': type('P', (), {'jump_type': JumpType.COSEISMIC_JUMP_DECAY})(),
                             'get_relaxation_cols': lambda self, relax: [7]})()
    manager = type('JM', (), {'get_geophysical_jump': lambda self, event_id: jump})()
    stn = type('S', (), {})()
    stn.network_code, stn.station_code = 'tst', code
    stn.etm = type('E', (), {'jump_manager': manager})()
    stn.postseismic_resolved = {} if resolved is None else {(EVENT, RELAX): resolved}
    return stn


def _constraint(with_nonsource=True):
    """A PostseismicConstraint without the fault geometry and grid its constructor needs:
    only the state the row sigmas and BaseConstraint.collect_constraints read."""
    c = PostseismicConstraint.__new__(PostseismicConstraint)
    c.event = type('Ev', (), {'id': EVENT})()
    c.relaxation = RELAX
    c.h_sigma, c.v_sigma = H, V
    if with_nonsource:
        c.nonsource_h_sigma, c.nonsource_v_sigma = NH, NV
    c.equations = []
    c.is_collision = False
    c.is_zero_tied = False
    return c


class TestRowSigma:

    def test_source_row_keeps_the_postseismic_sigma(self):
        np.testing.assert_allclose(_constraint().row_sigma(_station('src1', True)), [H, H, V])

    def test_nonsource_row_takes_the_nonsource_sigma(self):
        np.testing.assert_allclose(_constraint().row_sigma(_station('ns01', False)), [NH, NH, NV])

    def test_station_without_a_separability_entry_is_nonsource(self):
        """classify_station treats a gap in the table as not resolving; its row follows."""
        np.testing.assert_allclose(_constraint().row_sigma(_station('ns02')), [NH, NH, NV])

    def test_constraint_without_the_attribute_uses_the_configured_default(self):
        c = _constraint(with_nonsource=False)
        assert 'nonsource_h_sigma' not in vars(c)
        cfg = EtmStackerConfig()
        np.testing.assert_allclose(
            c.row_sigma(_station('ns03', False)),
            [cfg.postseismic_nonsource_h_sigma, cfg.postseismic_nonsource_h_sigma,
             cfg.postseismic_nonsource_v_sigma])

    def test_configured_defaults(self):
        cfg = EtmStackerConfig()
        assert cfg.postseismic_nonsource_h_sigma == pytest.approx(0.0003)
        assert cfg.postseismic_nonsource_v_sigma == pytest.approx(0.0009)
        assert cfg.postseismic_h_sigma == pytest.approx(0.003)


class TestCollection:

    @pytest.fixture
    def collected(self):
        sources = [_station('src1', True), _station('src2', True)]
        target = _station('ns01', False)
        c = _constraint()
        tp = 4
        # The mutual selection PostseismicConstraint makes (sources are targets too), and
        # an empty operator: only the sigmas are under test.
        c.select_stations = lambda all_stations, **kw: (sources, sources + [target])
        c._build_k_matrix = lambda station, constraining, grids, total: tuple(
            np.zeros((1, total * 3)) for _ in range(3))
        c.constrain_nearby_stations = lambda all_stations, total: None
        c.collect_constraints(sources + [target], tp, grids=None)
        return c, sources, target

    def test_each_row_gets_its_station_sigma(self, collected):
        c, sources, target = collected
        sigma = {eq.station.station_code: eq.constraint_sigma for eq in c.equations}
        assert set(sigma) == {'src1', 'src2', 'ns01'}
        np.testing.assert_allclose(sigma['src1'], [H, H, V])
        np.testing.assert_allclose(sigma['src2'], [H, H, V])
        np.testing.assert_allclose(sigma['ns01'], [NH, NH, NV])

    def test_update_weights_changes_the_source_rows_only(self, collected):
        c, _, _ = collected
        c.update_weights(0.005, 0.015)
        sigma = {eq.station.station_code: eq.constraint_sigma for eq in c.equations}
        np.testing.assert_allclose(sigma['src1'], [0.005, 0.005, 0.015])
        np.testing.assert_allclose(sigma['ns01'], [NH, NH, NV])


class TestUpdateNonsourceWeights:

    def test_sets_every_postseismic_constraint_and_the_config(self):
        """EtmStacker.update_nonsource_weights (shell: update_constraint
        postseismic_nonsource): every constraint's non-source rows, and the config a
        constraint added later is built from; the source rows are left alone."""
        from geode.etm.stacker.stacker import EtmStacker
        constraints = [_constraint(), _constraint(with_nonsource=False)]
        stacker = type('Stk', (), {})()
        stacker.config = EtmStackerConfig()
        stacker.constraint_registry = type('Reg', (), {'constraints': {'postseismic': constraints}})()
        EtmStacker.update_nonsource_weights(stacker, 0.001, 0.004)
        assert stacker.config.postseismic_nonsource_h_sigma == pytest.approx(0.001)
        assert stacker.config.postseismic_nonsource_v_sigma == pytest.approx(0.004)
        for c in constraints:
            np.testing.assert_allclose(c.row_sigma(_station('ns01', False)), [0.001, 0.001, 0.004])
            np.testing.assert_allclose(c.row_sigma(_station('src1', True)), [H, H, V])


class TestDeclaredFieldOnAnOlderInstance:

    def test_declared_field_missing_from_the_captured_set_can_be_set(self):
        """BaseDataClass captures its allowed attributes at creation; an instance restored
        from before a field was added carries a set without it. Simulated in memory."""
        cfg = EtmStackerConfig()
        object.__setattr__(cfg, '_allowed_attributes',
                           cfg._allowed_attributes - {'postseismic_nonsource_h_sigma'})
        cfg.postseismic_nonsource_h_sigma = 0.001
        assert cfg.postseismic_nonsource_h_sigma == pytest.approx(0.001)

    def test_undeclared_name_is_still_refused(self):
        with pytest.raises(AttributeError):
            EtmStackerConfig().postseismic_nonsorce_h_sigma = 0.001


class TestRegistryPickledWithTheSumConstraint:

    def test_the_removed_constraint_is_dropped_on_load(self):
        """A session saved before ADR-0019 carries a 'postseismic_sum' entry holding a
        PostseismicSumConstraint. Built in memory: a registry with that entry and that
        application order, pickled and loaded."""
        import pickle
        from geode.etm.stacker.constraints.registry import ConstraintRegistry
        from geode.etm.stacker.constraints.postseismic import PostseismicSumConstraint
        from geode.etm.stacker.types import ConstraintType
        old = ConstraintRegistry()
        stale = PostseismicSumConstraint()
        stale.constraint_type = ConstraintType.POSTSEISMIC_SUM
        stale.h_sigma, stale.v_sigma = 0.0003, 0.0009
        old.constraints['postseismic_sum'] = [stale]
        old._application_order = ['interseismic', 'vertical_velocity', 'coseismic',
                                  'postseismic', 'postseismic_sum', 'gap']
        loaded = pickle.loads(pickle.dumps(old))
        assert 'postseismic_sum' not in loaded.constraints
        assert loaded._application_order == ConstraintRegistry()._application_order
        assert set(loaded.constraints) == set(ConstraintRegistry().constraints)
