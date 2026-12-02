"""
Prediction of the stacker's model at a single station, from the interpolation
coefficients rather than from the display grid.

Each field's parameter at the station (interseismic velocity, coseismic offset,
postseismic decay amplitude) is a linear combination of the solved parameters of the
field's source stations, with the coefficients the solve itself uses to tie a station to
the field: BaseConstraint._build_k_matrix, the same rows constraints/sparse.py builds for a
sparse station. The parameter's formal sigma is propagated through the solution
covariance with the same row.

A station that is part of the stack and carries the field's parameter is predicted from
the OTHER sources only (leave-one-out): for a co- or postseismic field that is the row of
its own tie without the -1 on its own parameter; for the interseismic field, whose ties do
not leave the target out, the station and its co-located twins are removed from the
sources here. The prediction is therefore never the station's own estimate handed back.
Any other location -- a station outside the stack, a sparse station, or a stack station
that does not carry the parameter -- is predicted from all sources, as a sparse station is.

The model is only defined inside its validity window (station_validity_window): from the
date the station's location enters the hull of the stack's stations to the last epoch any
station in the stack observed.

fit_station_nuisance gives the terms of a station's own ETM that the stack does not model
(periodic terms and non-geophysical jumps, from the station's own fit, plus a constant
fitted to the data minus the prediction), to be removed from its data.
"""

from dataclasses import dataclass
from typing import List, Optional, Tuple

import numpy as np

from . import grid_system
from .data_classes import Station, EtmStackerField
from .types import ConstraintType
from .constraints.sparse import dedup_colocated_stations, drop_colocated_with
from ...Utils import stationID


@dataclass
class FieldPrediction:
    """One field's parameter at a station, from the interpolation coefficients."""
    field: EtmStackerField
    # (3,) E, N, U parameter value [m or m/yr] and its formal sigma
    value: np.ndarray
    sigma: np.ndarray
    # number of source stations the parameter is interpolated from
    n_sources: int
    # True when the station is a stack station predicted leave-one-out
    leave_one_out: bool
    # (3, 3 * total_parameters) E, N, U rows over the global [E..., N..., U...] parameter
    # vector: value = rows @ solution.flatten(); kept for predict_station_sigma
    rows: np.ndarray = None

    def parameters(self) -> Tuple[Tuple[np.ndarray, ...], Tuple[np.ndarray, ...]]:
        """value and sigma in the per-component format EtmStackerField.eval takes:
        [0, velocity] for the interseismic field, [amplitude] for the others."""
        if self.field.base_type == ConstraintType.INTERSEISMIC:
            return (tuple(np.array([0., v]) for v in self.value),
                    tuple(np.array([0., s]) for s in self.sigma))
        return (tuple(np.array([v]) for v in self.value),
                tuple(np.array([s]) for s in self.sigma))

    def eval(self, lon: float, lat: float, time_vector: np.ndarray) -> np.ndarray:
        """(3, len(time_vector)) displacement of this field at the station."""
        values, sigmas = self.parameters()
        return self.field.eval(lon, lat, time_vector, values=values, sigmas=sigmas)


def station_validity_window(stacker, lon: float, lat: float) -> Tuple[Optional[float], Optional[float]]:
    """
    (start, end) in fyear of the window in which the model is defined at (lon, lat).

    start is the date from which the location is inside the hull of the stack's stations,
    inflated by GridSystem.validity_buffer (grid_system.validity_for_points, the date
    constraints/sparse.station_validity_date gives a sparse station); None when the
    location is never inside it. end is the last epoch any station in the stack observed
    (DiagnosticsMixin.postseismic_rate_epoch): past it the model is an extrapolation, and
    it carries no event that happened after it.
    """
    value = grid_system.validity_for_points(stacker.stations, [lon], [lat],
                                            buffer_km=stacker.grids.validity_buffer)[0]
    start = None if np.isnan(value) else float(value)
    return start, stacker.postseismic_rate_epoch()


def _find_constraint(stacker, fld: EtmStackerField):
    """The registered constraint a field was built from."""
    constraints = stacker.constraint_registry.constraints
    if fld.base_type == ConstraintType.INTERSEISMIC:
        return constraints['interseismic'][0] if constraints['interseismic'] else None
    if fld.base_type == ConstraintType.COSEISMIC:
        return next((c for c in constraints['coseismic'] if c.event.id == fld.event.id), None)
    return next((c for c in constraints['postseismic']
                 if c.event.id == fld.event.id and c.relaxation == fld.relaxation), None)


def _point_station(stacker, network_code: str, station_code: str,
                   lon: float, lat: float, needs_vertical_response: bool) -> Station:
    """A Station that owns no parameter, at (lon, lat): a one-way prediction target for
    _build_k_matrix, as a sparse station is."""
    stn = Station(network_code, station_code, float(lon), float(lat))
    x, y = stacker.grids.transform_coordinate(lon, lat)
    stn.projected_coords = (float(np.squeeze(x)), float(np.squeeze(y)))
    if needs_vertical_response:
        # compute_constraint_coefficients reads target_station.vertical_response; see
        # constraints/sparse.build_fields, which does the same for a sparse station.
        stn.vertical_response = stacker.grids.compute_vertical_response_at_point(
            lon, lat, stacker.stations, stacker.config.vertical_method, stacker.config.tension)
    return stn


def _predict(stacker, row_e, row_n, row_u, own_cols=None
             ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Value, formal sigma and rows of a parameter whose (E, N, U) rows over the global
    [E..., N..., U...] parameter vector are row_e, row_n, row_u. own_cols, when given, are
    the target's own columns in those rows, cleared first (the -1 of a tie)."""
    rows = np.vstack([np.asarray(r, dtype=float).reshape(1, -1) for r in (row_e, row_n, row_u)])
    if own_cols is not None:
        rows[:, own_cols] = 0.
    value = rows @ np.asarray(stacker.solution).flatten()
    variance = np.einsum('ij,ij->i', rows @ stacker.covariance, rows)
    return value, np.sqrt(np.clip(variance, 0., None)), rows


def predict_station_parameters(stacker, network_code: str, station_code: str,
                               lon: float, lat: float) -> List[FieldPrediction]:
    """
    Every field of a solved stacker that applies at (lon, lat), with its parameter there
    computed from the interpolation coefficients (see the module docstring).

    A co- or postseismic field applies when the stack station of that name carries its
    parameter, or otherwise when the location is inside the event's region
    (EtmStackerField.in_region) -- the rule EtmStackerField.get_values_at_station
    applies. Fields with fewer than two sources are skipped: they have no interpolation.
    """
    if not getattr(stacker, 'solved', False):
        raise ValueError('the stacker has not been solved')

    tp = stacker.total_parameters
    sid = f'{network_code}.{station_code}'
    member = next((stn for stn in stacker.stations if stationID(stn) == sid), None)

    point = {}

    def point_station(vertical: bool) -> Station:
        if vertical not in point:
            point[vertical] = _point_station(stacker, network_code, station_code,
                                             lon, lat, vertical)
        return point[vertical]

    predictions: List[FieldPrediction] = []
    for fld in stacker.fields:
        constraint = _find_constraint(stacker, fld)
        if constraint is None:
            continue

        if fld.base_type == ConstraintType.INTERSEISMIC:
            sources = dedup_colocated_stations(
                [stn for stn in stacker.stations if stn.is_interseismic])
            if member is not None and member.normal_equations is not None:
                target = member
                sources = drop_colocated_with(member, sources)
            else:
                target = point_station(True)
        else:
            if member is not None and fld.carried_by(member):
                target = member
                # the tie's own source list, so the cached leave-one-out coefficients and
                # _get_target_cols index the same stations
                sources = constraint.field_station_list
            elif fld.in_region(lon, lat):
                target = point_station(False)
                sources = dedup_colocated_stations(constraint.field_station_list)
            else:
                continue

        n_sources = len([stn for stn in sources if stn is not target])
        if n_sources < 2:
            continue

        ke, kn, ku = constraint._build_k_matrix(target, sources, stacker.grids, tp)

        own_cols = None
        if target is member:
            own, _ = constraint._get_target_cols(target, sources)
            own = int(np.atleast_1d(own)[0])
            own_cols = np.array([own, own + tp, own + 2 * tp])

        value, sigma, rows = _predict(stacker, ke, kn, ku, own_cols)
        predictions.append(FieldPrediction(fld, value, sigma, n_sources, target is member, rows))

    return predictions


def predict_station_displacement(predictions: List[FieldPrediction], lon: float, lat: float,
                                 time_vector: np.ndarray) -> np.ndarray:
    """(3, len(time_vector)) E, N, U sum of every predicted field at the station."""
    model = np.zeros((3, np.size(time_vector)))
    for p in predictions:
        model += p.eval(lon, lat, time_vector)
    return model


def predict_station_sigma(stacker, predictions: List[FieldPrediction], lon: float, lat: float,
                          time_vector: np.ndarray, centered: bool = True) -> np.ndarray:
    """
    (3, len(time_vector)) E, N, U formal sigma of predict_station_displacement at each
    epoch, propagated through the full solution covariance: the model is
    sum_f b_f(t) * (r_f @ x), with b_f the field's temporal basis at unit amplitude and r_f
    its coefficient row, so its variance is b(t)^T (R C R^T) b(t). The fields share
    source stations, so their cross-covariances are included, not just each field's own
    sigma. Each component is propagated on its own (the E-N-U cross terms do not enter a
    per-component sigma).

    centered subtracts each basis' mean over time_vector first: when a constant is fitted
    to (or the mean removed from) data minus model, as test does, the part of the model
    uncertainty that is constant over the epochs is absorbed with it and must not count.
    """
    t = np.asarray(time_vector, dtype=float)
    if not predictions or t.size == 0:
        return np.zeros((3, t.size))

    bases = []
    for p in predictions:
        # the field's temporal basis: the field evaluated at unit amplitude
        values, sigmas = FieldPrediction(p.field, np.ones(3), np.zeros(3), p.n_sources,
                                         p.leave_one_out).parameters()
        b = np.asarray(p.field.eval(lon, lat, t, values=values, sigmas=sigmas), dtype=float)
        if centered:
            b = b - b.mean(axis=1, keepdims=True)
        bases.append(b)
    bases = np.stack(bases)                                   # (F, 3, n)

    sigma = np.zeros((3, t.size))
    for c in range(3):
        r = np.vstack([p.rows[c] for p in predictions])       # (F, 3tp)
        m = r @ stacker.covariance @ r.T                      # (F, F)
        b = bases[:, c, :]                                    # (F, n)
        sigma[c] = np.sqrt(np.clip(np.einsum('fn,fg,gn->n', b, m, b), 0., None))
    return sigma


@dataclass
class NuisanceFit:
    """Station-specific terms the stack does not model, removed from its data."""
    # (3, n) E, N, U nuisance at the epochs it was evaluated on
    values: np.ndarray
    # one label per term: 'constant', 'periodic', or 'jump yyyy ddd'
    labels: List[str]


def fit_station_nuisance(etm, residual: np.ndarray, use: np.ndarray) -> NuisanceFit:
    """
    The station's own nuisance terms at the epochs selected by `use` (a mask over
    etm.solution_data.time_vector). `residual` (3, n_use), E, N, U, is the data at those
    epochs minus the stack's prediction.

    The nuisance terms are the parts of the station's own ETM that the stack's fields do
    not describe: the periodic terms and every fitted non-geophysical jump (antenna,
    receiver and reference-frame changes), evaluated with the parameters of the station's
    own fit (etm.fit), plus a constant. The velocity and the geophysical jumps are not
    removed: they are what the model is being tested on.

    The periodic and jump amplitudes come from the station's own fit, where they are
    estimated together with the station's own velocity and jumps, as in
    constraints/sparse.clean_station_data. Re-estimating them on data minus the model,
    with the model held fixed, was tried and rejected: the jumps then act as piecewise
    offsets that absorb any trend the model gets wrong. On the Ecuador stack ecu.ljec's
    East is flat while the model rises about 10 mm over 2009-2019; the refitted
    2013 055 antenna jump put a 10 mm step into data that have none, and the East RMS
    fell from 19.8 to 5.8 mm, hiding the misfit the test exists to show. Only the
    constant is fitted to data minus the model (the mean of what is left), since the
    station's own constant is referenced to its own trajectory, not to the model's.

    A jump already removed from the data as a prefit model is not removed again (the same
    rule as clean_station_data).
    """
    design_matrix = etm.design_matrix
    n = design_matrix.time_vector.size
    use = np.asarray(use, dtype=bool)

    prefit_mjd = {model.date.mjd for model in etm.config.modeling.prefit_models
                  if getattr(model.p, 'object', None) == 'jump'}

    # E, N, U -> the fit's N, E, U component order
    neu_of = [1, 0, 2]
    values = np.zeros((3, int(use.sum())))
    labels = []
    for f in design_matrix.functions:
        if not f.fit or getattr(f, 'design', None) is None or np.size(f.design) == 0:
            continue
        if f.p.object == 'periodic':
            label = 'periodic'
        elif f.p.object == 'jump' and not f.is_geophysical():
            if f.date.mjd in prefit_mjd:
                continue
            label = f'jump {f.date.yyyyddd()}'
        else:
            continue
        term = np.zeros((3, int(use.sum())))
        for c in range(3):
            params = f.p.params[neu_of[c]]
            if params is None or np.size(params) == 0 or np.all(np.isnan(params)):
                continue
            v = np.broadcast_to(np.asarray(f.eval(neu_of[c]), dtype=float), (n,))
            term[c] = v[use]
        if np.any(term):
            values += term
            labels.append(label)

    values += (np.asarray(residual, dtype=float) - values).mean(axis=1, keepdims=True)
    labels.insert(0, 'constant')
    return NuisanceFit(values, labels)
