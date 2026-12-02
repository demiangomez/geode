"""
Which stations' own data resolve a postseismic decay, and which events nobody resolves.

Measures one thing: for a (station, event, relaxation) triple the s-score admitted, does
that station's own record determine the decay amplitude? The measure is the one
jump_manager already defines for its own (standalone-fit) purposes -- the fraction of the
decay column's variance left after projecting out a constant and a linear trend over the
station's own epochs. It is computed from the station's own design, before any shared
solve, so unlike the interseismic velocity sigma of constraints/separability.py it is a
prior quantity: it cannot credit a constraint by reading a covariance that constraint
produced.

Being resolved or not is a property of the data, NOT a mechanism and not a code path. A
parameter the station's own normal equations leave undetermined is anchored by its
neighbours through the constraint equation that already ties it to them -- that is simply
what the joint least-squares solve does with a column its own block cannot invert, and it
happens whether or not anything here labels the station. Nothing is substituted,
tightened or borrowed. There is no second kind of station.

So the labels below change exactly one thing: whether a station's parameter enters the
interpolation basis that defines the field (BaseConstraint's `constraining` list), as
opposed to merely being tied to it. Every admitted station is a target either way. That
is a real modelling choice -- a parameter determined by the constraint rather than by
data carries no independent information about the field, and feeding it back in as a
source re-asserts the field at that point -- but it is a narrow one, and the amplitude at
an unresolved station comes out the same either way.

The decision that does change the model is the other one: an event with fewer than
MIN_SOURCES resolving stations anywhere has no station whose data can estimate its
amplitude at all. There is nothing for the constraint to propagate from, BaseConstraint
falls back to a zero tie, and a zero tie on a column the transient really occupies is
worse than no column -- the signal still lands in the velocity AND the model now asserts
the amplitude is zero. Those events lose their decay network-wide.

Dropping is therefore a decision about an EVENT and never about a station. A transient
that started well before one station's record is unresolvable at that station but may be
perfectly resolvable at a neighbour that was already running; the first station keeps its
column and the solve anchors it. Deleting it instead would move a signal worth several
mm/yr into that station's velocity.

Two properties of the original behavior this is meant to fix:

  - The decision was network-wide and binary, so a station whose record resolves an
    event perfectly well lost the column because its neighbors did not.
  - classify_station decided from jump.p.jump_type, which the drop itself mutates
    (COSEISMIC_JUMP_DECAY -> COSEISMIC_ONLY), so the decision was a one-way ratchet: once
    an event was dropped, re-running the same test could never restore it, however many
    resolving stations were added afterwards. Assignment here reads only the observation
    epochs, the event date and the station's own normal equations, so it is idempotent.

Separability answers one question about one column: is the decay distinguishable from a
constant and a trend? It cannot see the rest of the station's design, so it misses the
cases where the column is collinear with other columns: two decays in one short record,
or a gap across the onset that also holds an equipment jump. Those parameters are in, or
next to, the null space of the station's own normal equations. Their own-data estimates
measured 0.1-18 m on the Ecuador stack, with sigmas from 53 mm to infinite; every
determined source was 27 mm or better. own_data_sigmas measures that directly, for the
coseismic offsets too. A parameter above EtmStackerConfig.source_sigma_limit is not a
source anywhere -- not in the leave-one-out ties, not in the grid field, not in the plane
selection -- because the ties it would feed are what set its value. Being undetermined is
the coseismic counterpart of not resolving a decay, and for decays it is part of the
same test: resolved means resolves() and determined().

Removing a column can only lower the other columns' sigmas, so after the caller drops an
event and rebuilds the normal equations, a second pass can promote stations but never
demote one.
"""
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from tqdm import tqdm

from .. import console
from ...core.type_declarations import JumpType
from ....Utils import stationID

# Interpolation needs two points to interpolate between. See the module docstring for
# why one is not merely weaker but actively harmful.
MIN_SOURCES = 2


def decay_separability(time_vector: np.ndarray, eq_fyear: float,
                       relaxation: float) -> float:
    """
    Fraction of a decay column's variance that survives projecting out a constant and a
    linear trend over `time_vector` (decimal years).

    This is jump_manager._postseismic_is_separable's own measure, with one difference
    that matters here: the column is built as the design matrix builds it -- zero before
    the event, log(1 + dt/tau) after -- rather than as the plain logarithm. That function
    only ever sees events predating the record, where the two agree; role assignment also
    has to score events that fall inside a station's span, where the plain logarithm is
    undefined for the pre-event epochs.

    1.0 means the column is orthogonal to a constant and a trend over this span and the
    station determines the amplitude on its own. Values near zero mean the column IS a
    constant plus a trend there, so a free parameter on it estimates nothing and competes
    with the velocity for the same signal.

    Degenerate inputs return 0.0, i.e. "this record determines nothing about the
    amplitude": fewer epochs than the basis has vectors, a non-positive relaxation whose
    column is undefined, and a record that ends before the event all leave the amplitude
    unestimable from this station alone. 0.0 routes such a station to BORROW, where the
    field supplies the amplitude; returning 1.0 would make it a SOURCE and let a station
    that measured nothing define the field for everyone else.
    """
    if time_vector.size < 3 or relaxation <= 0:
        return 0.0

    # orthonormal basis for span(1, t): projecting onto it removes exactly what the
    # station's own intercept and velocity terms would absorb inside the fit
    q, _ = np.linalg.qr(np.column_stack([np.ones(time_vector.size),
                                         time_vector - time_vector.min()]))

    column = np.zeros(time_vector.size)
    after = time_vector >= eq_fyear
    if not np.any(after):
        return 0.0
    column[after] = np.log(1.0 + (time_vector[after] - eq_fyear) / relaxation)

    centred = column - column.mean()
    total = float(centred @ centred)
    if total <= 0.:
        return 0.0

    residual = column - q @ (q.T @ column)
    return float(residual @ residual) / total


def _decay_jump(stn, event_id: str):
    """The station's active decay-bearing jump for this event, or None."""
    jump = stn.etm.jump_manager.get_geophysical_jump(event_id)
    if jump is None or not jump.fit:
        return None
    if jump.p.jump_type not in (JumpType.COSEISMIC_JUMP_DECAY,
                                JumpType.POSTSEISMIC_ONLY):
        return None
    return jump


def score_pairs(stacker, stations: Optional[Sequence] = None
                ) -> Dict[Tuple[str, str, float], float]:
    """
    Separability of every (station, event, relaxation) triple the s-score admitted.

    Keyed by (station id, event id, relaxation) so the result survives the normal-equation
    rebuild that dropping an event forces, which invalidates station object identity's
    usefulness as a key but not the ids.

    `stations` defaults to the stacker's full stations -- the ones that own trajectory
    parameters, and therefore the only ones whose resolving the amplitude keeps an event
    alive. Pass stacker.sparse_stations to score the rest for reporting (see
    sparse_resolvers); their scores must not feed the decision, because a sparse station
    has no decay parameter at all, so its record resolving the amplitude puts nothing
    into the system.
    """
    stations = stacker.stations if stations is None else stations
    scores: Dict[Tuple[str, str, float], float] = {}
    for stn in stations:
        t = np.array([d.fyear for d in stn.etm.solution_data.coordinates.dates])
        sid = stationID(stn)
        for event in stacker.earthquakes:
            jump = _decay_jump(stn, event.id)
            if jump is None:
                continue
            for relax in np.atleast_1d(stacker.config.relaxation):
                # Skip a relaxation this jump does not carry a column for: scoring it
                # would record a role for a parameter that does not exist, and
                # classify_station -- which checks get_relaxation_cols first -- would
                # never read it back.
                if not jump.get_relaxation_cols(float(relax)):
                    continue
                scores[(sid, event.id, float(relax))] = decay_separability(
                    t, float(event.date.fyear), float(relax))
    return scores


def resolves(separability: float, tolerance: float) -> bool:
    """
    Whether a separability clears the cutoff, i.e. whether this record determines the
    amplitude on its own.

    Zero is excluded explicitly rather than left to `>= tolerance`, because a tolerance of
    0 is a legitimate setting ("every admitted station with post-event data counts") and
    decay_separability reserves exactly 0.0 for the degenerate cases where the station
    measured nothing at all. Those never count, whatever the cutoff.
    """
    return separability > 0.0 and separability >= tolerance


# A direction of a station's own (Jacobi-scaled) normal matrix with an eigenvalue below
# _NULL_RCOND times the largest is unobservable; a parameter with more than _NULL_WEIGHT
# of its weight on such directions has no own-data estimate at all (infinite sigma). The
# same thresholds as the 2026-11-29 Okada study, which found the singular cases at 1e-28
# to 1e-31 against 6e-3 and up for the determined ones, so the exact values are not
# critical.
_NULL_RCOND = 1e-12
_NULL_WEIGHT = 1e-6


def own_sigmas(stn, prior: Optional[np.ndarray] = None) -> np.ndarray:
    """
    (3, p) own-data sigma [m] of every parameter of a full station, East, North, Up, in
    the station's local column order. From its own normal equations, before any
    constraint, and with the station's weight scale divided out
    (EtmStackerConfig.station_weight_scale and the upweighting of short records), so it
    is the uncertainty the station's data support rather than its weight in the stack.
    Infinite for a parameter in the null space of those equations.

    `prior` (3, p), weights [1/m^2], 0 for none: pseudo-observations on parameters the
    station will not determine itself -- the ties the stack will give them (see
    own_data_sigmas). They enter every OTHER parameter's sigma, so a column fixed by the
    network does not count as a free direction against its neighbours; a parameter's own
    prior never counts for itself (removed exactly, a rank-one downdate), so a tied
    parameter keeps the sigma its data alone give it.
    """
    neq = stn.normal_equations
    out = np.full((3, neq.parameter_count), np.inf)
    for i in range(3):
        n = np.asarray(neq.neq[i], dtype=float).copy()
        # the prior in the same units as n, which carries the weight scale
        p_i = (np.zeros(n.shape[0]) if prior is None
               else np.asarray(prior[i], dtype=float) * neq.weight_scale)
        n[np.diag_indices_from(n)] += p_i
        d = np.sqrt(np.clip(np.diag(n), 0.0, None))
        live = d > 0
        if not live.any():
            continue
        # Jacobi scaling makes the rank decision independent of the columns' units
        # (years, metres per year, unit steps) and leaves which parameters touch the null
        # space unchanged.
        w, v = np.linalg.eigh(n[np.ix_(live, live)] / np.outer(d[live], d[live]))
        keep = w > _NULL_RCOND * w.max()
        null_weight = np.sum(v[:, ~keep] ** 2, axis=1)
        s_scaled = np.sum(v[:, keep] ** 2 / w[keep], axis=1)
        # Remove each parameter's own prior from its own variance: for M = N + d e e^T,
        # ((M - d e e^T)^-1)_jj = s / (1 - d s) with s = (M^-1)_jj; d s -> 1 means its
        # data alone leave it undetermined.
        d_scaled = p_i[live] / d[live] ** 2
        denom = 1.0 - d_scaled * s_scaled
        own = np.where(denom > 1e-9, s_scaled / np.where(denom > 1e-9, denom, 1.0), np.inf)
        var = own / d[live] ** 2 * neq.weight_scale
        sig = np.sqrt(var)
        sig[null_weight > _NULL_WEIGHT] = np.inf
        out[i, live] = sig
    return out


def own_data_sigmas(stacker, desc: Optional[str] = None
                    ) -> Dict[Tuple[str, str, Optional[float]], np.ndarray]:
    """
    Own-data sigma (E, N, U) [m] of every co- and postseismic parameter of the full
    stations, keyed (station id, event id, relaxation), relaxation None for the coseismic
    offset. Covers the same (station, event, relaxation) triples as score_pairs.

    A decay the station cannot separate (decay_separability below
    postseismic_role_tolerance) is never a source (assign requires separability), so the
    stack ties it to its field as a non-source row, at postseismic_nonsource_h_sigma /
    _v_sigma (PostseismicConstraint.row_sigma, ADR-0018). It enters every other
    parameter's sigma with that tie as a prior, not as a free column (ADR-0021). Free, a
    nearly flat decay of an event long before the record left the decays of later events
    undetermined (col.vivi: the 1991-1992 decays, separability 0.003, against the 2004
    one).

    A separable decay gets no prior, even one whose own-data sigma turns out above
    source_sigma_limit and which the stack therefore also ties as a non-source: its sigma
    is what this function measures, and a prior that depended on the outcome would make
    each parameter's verdict depend on its neighbours' verdicts. With no prior, every
    separable decay is tested against the station's other separable columns as free
    parameters, which can only overstate a sigma, never understate it.

    desc, when given, shows a transient per-station progress bar with that label (the
    stacker's constraints step passes one per stage-two pass); None runs silently.
    """
    tolerance = stacker.config.postseismic_role_tolerance
    tie = np.array([stacker.config.postseismic_nonsource_h_sigma,
                    stacker.config.postseismic_nonsource_h_sigma,
                    stacker.config.postseismic_nonsource_v_sigma], dtype=float)
    relaxations = [float(r) for r in np.atleast_1d(stacker.config.relaxation)]
    out: Dict[Tuple[str, str, Optional[float]], np.ndarray] = {}
    for stn in tqdm(stacker.stations, ncols=console.WIDTH, desc=desc, unit='stn', leave=False,
                    disable=None if desc is not None else True):
        sid = stationID(stn)
        t = np.array([d.fyear for d in stn.etm.solution_data.coordinates.dates])
        columns = []    # (event id, relaxation or None, local column)
        prior = np.zeros((3, stn.normal_equations.parameter_count))
        for event in stacker.earthquakes:
            jump = stn.etm.jump_manager.get_geophysical_jump(event.id)
            if jump is None or not jump.fit:
                continue
            if jump.p.jump_type < JumpType.POSTSEISMIC_ONLY:
                columns.append((event.id, None, jump.get_jump_col()))
            if jump.p.jump_type in (JumpType.COSEISMIC_JUMP_DECAY, JumpType.POSTSEISMIC_ONLY):
                for relax in relaxations:
                    cols = jump.get_relaxation_cols(relax)
                    if not cols:
                        continue
                    col = int(np.atleast_1d(cols)[0])
                    columns.append((event.id, relax, col))
                    if not resolves(decay_separability(t, float(event.date.fyear), relax),
                                    tolerance):
                        prior[:, col] = 1.0 / tie ** 2
        if not columns:
            continue
        sig = own_sigmas(stn, prior)
        for event_id, relax, col in columns:
            out[(sid, event_id, relax)] = sig[:, col]
    return out


def determined(sigma: Optional[np.ndarray], limit: float) -> bool:
    """Whether an own-data sigma (E, N, U) clears EtmStackerConfig.source_sigma_limit,
    judged on the larger of East and North. A missing sigma counts as undetermined, the
    choice that cannot promote an unevaluated parameter to a source."""
    if sigma is None or not np.all(np.isfinite(sigma)):
        return False
    return float(max(sigma[0], sigma[1])) <= limit


def assign(stacker, tolerance: float, sigma_limit: float,
           sigmas: Optional[Dict[Tuple[str, str, Optional[float]], np.ndarray]]
           ) -> Tuple[Dict[Tuple[str, str, float], bool], List[str]]:
    """
    Score every admitted (station, event, relaxation) triple and report the events no
    station can resolve.

    Returns (resolved, unresolvable). `resolved` is True/False per triple, including the
    triples of an unresolvable event. `unresolvable` is the event ids the caller drops
    (EarthquakeCatalogMixin.assign_postseismic_roles); this function does not mutate the
    stack.

    tolerance is the separability cutoff; at 0 every admitted station with any post-event
    data counts as resolving, provided its own data determine the amplitude: `sigmas`
    (own_data_sigmas) within sigma_limit. With `sigmas` None only separability is
    tested -- the first stage of EarthquakeCatalogMixin.assign_postseismic_roles.
    """
    scores = score_pairs(stacker)

    # Grouped per (event, relaxation): a decay column exists per relaxation, so
    # resolvability is a property of a layer, not of the event as a whole.
    by_layer: Dict[Tuple[str, float], List[Tuple[str, bool]]] = {}
    for (sid, eid, relax), sep in scores.items():
        ok = (resolves(sep, tolerance)
              and (sigmas is None or determined(sigmas.get((sid, eid, relax)), sigma_limit)))
        by_layer.setdefault((eid, relax), []).append((sid, ok))

    resolved: Dict[Tuple[str, str, float], bool] = {}
    unresolvable: List[str] = []
    for event in stacker.earthquakes:
        layers = {k: v for k, v in by_layer.items() if k[0] == event.id}
        if not layers:
            continue

        # "Any layer", not "this layer": the demotion below takes the whole jump
        # (COSEISMIC_JUMP_DECAY -> COSEISMIC_ONLY removes every relaxation column at
        # once), so dropping on the weakest layer's evidence would delete columns the
        # strongest layer supports. Distinct station ids, not pair counts -- one station
        # scored under two relaxations is still one station, and counting it twice let a
        # single-station event clear MIN_SOURCES.
        if not any(len({sid for sid, ok in pairs if ok}) >= MIN_SOURCES
                   for pairs in layers.values()):
            unresolvable.append(event.id)

        for (eid, relax), pairs in layers.items():
            for sid, ok in pairs:
                resolved[(sid, eid, relax)] = ok

    return resolved, unresolvable


def anchors(stations: Sequence, eq_fyear: float) -> List:
    """
    The stations whose record starts before the event, i.e. straddles its onset.

    A different question from separability, and the one that decides whether an event's
    field has a DATUM. The postseismic ties are purely relative -- each station's
    amplitude is set equal to a weighted interpolation of its neighbours', and those
    weights sum to one -- so a spatially uniform set of amplitudes satisfies every tie
    exactly. The network-wide level of each event is therefore fixed only by stations
    whose own data can measure it absolutely, and only a record spanning the onset can.

    Measured on the Ecuador stack, this splits the catalogue into three regimes:

      0 anchors   nothing measures the level anywhere, so it collapses to ~0. Harmless.
      1 anchor    that station's own amplitude is broadcast to every other station by
                  the relative ties. usp0008ssb (1998.6, M7.2) came out as -20 mm across
                  33 stations spanning 700 km with 3.3 mm of spatial variation -- a
                  common mode wearing a field's clothes.
      >=2         the level is over-determined and the field is real: Pedernales shows
                  60 mm of spread against a -12 mm mean.

    Separability answers whether a station's own parameter should be free; this answers
    whether the event has a level at all. Using one measure for both is what let the
    one-anchor case through: usp0008ssb has three stations above the separability cutoff
    and exactly one anchor.
    """
    return [stn for stn in stations
            if min(d.fyear for d in stn.etm.solution_data.coordinates.dates) <= eq_fyear]


def sparse_resolvers(stacker, tolerance: float) -> Dict[str, List[Tuple[str, float]]]:
    """
    Sparse stations that would resolve an event, keyed by event id.

    Reporting only -- score_pairs deliberately leaves them out of the decision, because a
    sparse station owns no decay parameter at all. The point of surfacing them is that an
    event with no full resolver and two sparse ones is not really unresolvable: it is
    evidence that the completeness gate (EtmStackerConfig.min_span_completion) is
    throwing away the stations that would have resolved it. On the Ecuador stack
    usp000fmtk (2007.69, M6.8) is exactly that case -- four sparse stations caught the
    onset with 18 years of post-event record.
    """
    out: Dict[str, List[Tuple[str, float]]] = {}
    for (sid, eid, _relax), sep in score_pairs(
            stacker, stacker.sparse_stations).items():
        if resolves(sep, tolerance):
            out.setdefault(eid, []).append((sid, sep))
    return {k: sorted(v, key=lambda p: -p[1]) for k, v in out.items()}


def summarize(stacker, resolved: Dict[Tuple[str, str, float], bool],
              unresolvable: List[str],
              sparse: Optional[Dict[str, List[Tuple[str, float]]]] = None,
              undetermined: Optional[set] = None,
              reasons: Optional[Dict[str, str]] = None,
              evaluated: Optional[set] = None
              ) -> List[List[str]]:
    """Per-event resolving/anchored station counts, for the console table.
    `undetermined` is the (station id, event id) pairs whose decay the station's own data
    do not determine (own_data_sigmas above the limit); they are counted among the
    anchored stations and again in their own column, which reads '-' for an event not in
    `evaluated` (dropped on separability before own-data sigmas were computed).
    `reasons` replaces the default note of a dropped event."""
    sparse = sparse or {}
    undetermined = undetermined or set()
    dropped = set(unresolvable)
    rows = []
    for event in sorted(stacker.earthquakes, key=lambda e: e.date.fyear):
        mine = [(sid, ok) for (sid, eid, _x), ok in resolved.items() if eid == event.id]
        if not mine:
            continue
        # Distinct stations, so a two-relaxation catalogue does not report twice the
        # network. A station that resolves one layer and not another counts as resolving:
        # its data determines an amplitude for the event.
        res = {sid for sid, ok in mine if ok}
        anchored = {sid for sid, ok in mine if not ok} - res

        note = ''
        if event.id in dropped:
            note = (reasons or {}).get(event.id, 'decay dropped')
            if event.id in sparse:
                names = ', '.join(s for s, _ in sparse[event.id][:4])
                note += f' -- but {len(sparse[event.id])} sparse resolve it ({names})'
        n_undetermined = (str(sum(1 for sid in anchored if (sid, event.id) in undetermined))
                          if evaluated is None or event.id in evaluated else '-')
        rows.append([event.id, f'{event.date.fyear:.2f}', f'{event.magnitude:.1f}',
                     str(len(res)), str(len(anchored)), n_undetermined, note])
    return rows
