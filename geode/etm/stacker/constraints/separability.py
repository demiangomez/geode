"""
Which stations' velocities are separated from their own postseismic decay, and may
therefore define the interseismic field.

etm_builder.create_station answers this with a data-availability test: a station is
is_interseismic if its first geophysical jump postdates its first observation, i.e. if
it has clean pre-event data. That is a proxy for the question that matters -- is this
station's velocity parameter actually the interseismic rate -- and the proxy fails in
both directions.

It is too generous when a pre-onset decay term has been dropped from the fit: the column
is gone but the transient is not, so the velocity absorbs its gradient and the station
is promoted to interseismic while carrying exactly the bias it is then asked to define
the field with. It is too strict in a subduction zone with a generous earthquake
catalogue, where every station has some event before its first epoch and the eligible
set collapses to zero -- at which point InterseismicConstraint has nothing to
interpolate between at all.

What actually decides it is not whether the station saw the event, but whether the
MODEL separates its velocity from its decay amplitudes -- and in a stacker that is not a
property of the station alone. A station that came online years after an event cannot
resolve the decay from its own data, but the shared postseismic field can supply the
amplitude from the stations that do have early post-event data, and once it does, the
station's velocity parameter is free to be interseismic.

So the test here is posterior rather than prior: it asks how well the velocity is
determined with the station's decay amplitudes free, in the system as it actually stands
with the postseismic ties already applied, and admits the station when that formal
sigma is small enough in absolute terms (velocity_sigmas).

An earlier version divided that sigma by the one the velocity would have with the decays
known, and thresholded the ratio. A ratio is scale-free, and it ranked stations
backwards: a long record knows its velocity to 0.01-0.05 mm/yr once its decays are
fixed, so a velocity determined to 0.4 mm/yr with them free scored 20-40, while a
2.6-year record whose decays the postseismic field pins scored 3 with a velocity sigma
of 1-2 mm/yr. What the interseismic field needs from a source is an accurate velocity,
which is the absolute sigma (ADR-0013).
"""

from typing import Dict, List

import numpy as np

from .. import console
from ..data_classes import Station
from ....Utils import stationID


def _station_block(stacker, stn: Station, component: int) -> List[int]:
    """Global column indices of this station's velocity (first) and every active decay
    amplitude, for one component. Coseismic offsets are excluded: a step is not
    collinear with a trend, so it does not compete with velocity the way a decay does."""
    tp = stacker.total_parameters
    offset = component * tp

    cols = [int(stn.get_velocity_column()) + offset]
    for jump in stn.etm.jump_manager.jumps:
        if not jump.is_geophysical() or not jump.fit:
            continue
        for relax in stacker.config.relaxation:
            col = stn.get_postseismic_column(jump.earthquake.id, relax)
            if col is None:
                continue
            for c in np.atleast_1d(col):
                cols.append(int(c) + offset)
    return cols


def velocity_sigmas(stacker, base_neq: np.ndarray, system_neq: np.ndarray,
                    stn: Station) -> np.ndarray:
    """
    Formal sigma [m/yr] of this station's velocity, East, North, Up, with its own decay
    amplitudes free and everything outside its block held fixed.

    The station's data enter at their own weight rather than their weight in the stack:
    its block of base_neq (its normal equations alone) is divided by its weight scale, as
    roles.own_sigmas does, and the constraint contribution (system_neq - base_neq) is
    kept as it is. Upweighting a short record therefore does not make its velocity look
    better determined than its data allow. Not scaled by the variance of unit weight,
    which the probe precedes.

    Holding the sources of the postseismic fields fixed makes this optimistic for a
    station whose decays the fields supply: each such decay enters as a prior at the
    postseismic tie sigma around a prediction taken as exact.

    Infinite for a component whose block is singular.
    """
    w = float(stn.normal_equations.weight_scale)
    out = np.full(3, np.inf)
    for component in range(3):
        cols = _station_block(stacker, stn, component)
        idx = np.ix_(cols, cols)
        base = base_neq[idx]
        block = base / w + (system_neq[idx] - base)
        try:
            var = float(np.linalg.inv(block)[0, 0])
        except np.linalg.LinAlgError:
            continue
        if var > 0. and np.isfinite(var):
            out[component] = np.sqrt(var)
    return out


def eligibility_enabled(config) -> bool:
    """True when any interseismic eligibility test is set, i.e. when the solver must run
    the probe; otherwise create_station's pre-event-data rule stands."""
    return bool(config.interseismic_max_h_velocity_sigma
                or config.interseismic_max_v_velocity_sigma)


def apply_interseismic_eligibility(stacker, system_neq: np.ndarray,
                                   base_neq: np.ndarray) -> Dict[str, dict]:
    """
    Re-decide station.is_interseismic in place: a station is eligible when the larger of
    its East and North velocity sigmas is within
    EtmStackerConfig.interseismic_max_h_velocity_sigma and its Up sigma within
    interseismic_max_v_velocity_sigma (a limit of 0 skips that component).

    system_neq must already carry the co/postseismic constraints and must NOT carry the
    interseismic one: those ties are what the network knows about this station's decays,
    while the interseismic field is the thing being decided, and including it would let a
    station's eligibility rest partly on the field it is about to help define. base_neq is
    the same system before any constraint, which velocity_sigmas needs to take the
    station's weight scale out of its data alone.

    No-op (leaving create_station's pre-event-data rule in place) when both limits are 0.
    Returns, per station, both sigmas [m/yr] and the decision.
    """
    cfg = stacker.config
    max_h = cfg.interseismic_max_h_velocity_sigma
    max_v = cfg.interseismic_max_v_velocity_sigma
    if not eligibility_enabled(cfg):
        return {}

    tests = []
    if max_h:
        tests.append(f'horizontal velocity sigma <= {max_h * 1000.:g} mm/yr')
    if max_v:
        tests.append(f'vertical velocity sigma <= {max_v * 1000.:g} mm/yr')

    result = {}
    changed = []
    for stn in stacker.stations:
        name = stationID(stn)
        sig = velocity_sigmas(stacker, base_neq, system_neq, stn)
        sig_h = float(max(sig[0], sig[1]))
        sig_v = float(sig[2])

        eligible = (not max_h or sig_h <= max_h) and (not max_v or sig_v <= max_v)
        result[name] = dict(h_sigma=sig_h, v_sigma=sig_v, eligible=eligible)
        if eligible != stn.is_interseismic:
            changed.append((name, stn.is_interseismic, eligible, sig_h, sig_v))
        stn.is_interseismic = eligible

    def fmt(value):
        return 'inf' if not np.isfinite(value) else f'{value * 1000.:.2f}'

    eligible = sorted(n for n, r in result.items() if r['eligible'])
    console.result('Interseismic-eligible stations',
                   f'{len(eligible)} of {len(result)} ({"; ".join(tests)})')

    if changed:
        console.step(f'interseismic eligibility changed for {len(changed)} station(s)')
        console.table(['station', 'was', 'now', 'sigma h mm/yr', 'sigma v mm/yr'],
                      [[n, 'yes' if was else 'no', 'yes' if now else 'no', fmt(sh), fmt(sv)]
                       for n, was, now, sh, sv in sorted(changed, key=lambda c: c[3])],
                      align='lllrr')

    if len(eligible) < 2:
        console.warn(f'only {len(eligible)} station(s) determine their velocity within the '
                     f'interseismic limits; the interseismic field cannot be interpolated '
                     f'and the solve will refuse')

    return result
