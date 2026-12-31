"""
Unit tests for EtmStacker.update_weights / update_nonsource_weights (shell:
update_constraint).

Tests cover:
- update_nonsource_weights marks the stored solution as not current, as update_weights
    does, so plot and interpolate_fields_to_grid do not use it
- a type-wide update_weights writes that type's config sigma; one narrowed to an event
    leaves the config alone
- update_weights with neither a type nor an event reaches every constraint of every type
    and writes every type's config sigma
- update_weights without both sigmas is refused
All built in memory: a stand-in registry of stand-in constraints.
"""

import pytest

from geode.etm.stacker.data_classes import EtmStackerConfig
from geode.etm.stacker.stacker import EtmStacker
from geode.etm.stacker.types import ConstraintType


class _Constraint:
    def __init__(self, constraint_type, event_id=None, relaxation=None):
        self.constraint_type = constraint_type
        self.event = type('Ev', (), {'id': event_id})()
        self.relaxation = relaxation
        self.h_sigma, self.v_sigma = 0.001, 0.002
        self.nonsource_h_sigma, self.nonsource_v_sigma = 0.0003, 0.0009

    def short_description(self):
        return f'{self.constraint_type} {self.event.id}'

    def update_weights(self, h, v):
        self.h_sigma, self.v_sigma = h, v


def _stacker():
    stk = type('Stk', (), {'_CONFIG_SIGMA_FIELDS': EtmStacker._CONFIG_SIGMA_FIELDS})()
    stk.config = EtmStackerConfig()
    stk.solved = True
    stk.constraint_registry = type('Reg', (), {})()
    stk.constraint_registry.constraints = {
        'interseismic': [_Constraint(ConstraintType.INTERSEISMIC)],
        'vertical_velocity': [],
        'coseismic': [_Constraint(ConstraintType.COSEISMIC, 'ev1'),
                      _Constraint(ConstraintType.COSEISMIC, 'ev2')],
        'postseismic': [_Constraint(ConstraintType.POSTSEISMIC, 'ev1', 0.5),
                        _Constraint(ConstraintType.POSTSEISMIC, 'ev2', 0.5)],
        'gap': [],
    }
    return stk


def test_update_nonsource_weights_marks_the_solution_stale():
    stk = _stacker()
    EtmStacker.update_nonsource_weights(stk, 0.001, 0.004)
    assert stk.solved is False


def test_type_wide_update_writes_the_config():
    stk = _stacker()
    EtmStacker.update_weights(stk, constraint_type='postseismic', h_sigma=0.005, v_sigma=0.015)
    assert stk.config.postseismic_h_sigma == pytest.approx(0.005)
    assert stk.config.postseismic_v_sigma == pytest.approx(0.015)
    # other types untouched
    assert stk.config.coseismic_h_sigma == pytest.approx(EtmStackerConfig().coseismic_h_sigma)
    assert stk.solved is False


def test_vertical_velocity_update_writes_its_single_sigma():
    stk = _stacker()
    EtmStacker.update_weights(stk, constraint_type='vertical_velocity',
                              h_sigma=float('inf'), v_sigma=0.004)
    assert stk.config.vertical_velocity_sigma == pytest.approx(0.004)


def test_event_update_leaves_the_config_alone():
    stk = _stacker()
    before = EtmStackerConfig().postseismic_h_sigma
    EtmStacker.update_weights(stk, constraint_type='postseismic', event_id='ev1',
                              h_sigma=0.005, v_sigma=0.015)
    post = stk.constraint_registry.constraints['postseismic']
    assert post[0].h_sigma == pytest.approx(0.005)
    assert post[1].h_sigma == pytest.approx(0.001)
    assert stk.config.postseismic_h_sigma == pytest.approx(before)


def test_no_type_and_no_event_reaches_every_constraint():
    """constraints.values() is a list per type; iterating it unflattened raised
    AttributeError on the first list."""
    stk = _stacker()
    EtmStacker.update_weights(stk, h_sigma=0.007, v_sigma=0.021)
    for constraints in stk.constraint_registry.constraints.values():
        for c in constraints:
            assert (c.h_sigma, c.v_sigma) == pytest.approx((0.007, 0.021))
    for h_field, v_field in EtmStacker._CONFIG_SIGMA_FIELDS.values():
        if h_field:
            assert getattr(stk.config, h_field) == pytest.approx(0.007)
        assert getattr(stk.config, v_field) == pytest.approx(0.021)


def test_sigmas_are_required():
    with pytest.raises(ValueError):
        EtmStacker.update_weights(_stacker(), constraint_type='postseismic')
