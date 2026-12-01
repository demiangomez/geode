"""
Interactive diagnostics for the stacker: the map/grid plot, and re-running a single
station's ETM with the stacked solution (or, for a sparse station, the interpolated
field) folded in as a constraint, for visual inspection.
"""

import copy
import logging
from typing import Optional, Tuple

import numpy as np
from tqdm import tqdm

logger = logging.getLogger(__name__)

# How many times the station's own data a constraint weighs in the constrained refit
# (LeastSquares.constraint_data_ratio): the refit lands within 1 / (1 + ratio) of the
# stacked value, i.e. 0.01% of any disagreement with the data.
REFIT_CONSTRAINT_RATIO = 1e4

from . import etm_builder
from . import grid_system
from .constraints import sparse as sparse_constraint
from .types import ConstraintType
from ..core.etm_engine import EtmEngine
from ..core.type_declarations import SolutionType, JumpType
from ..core.data_classes import AdjustmentModels
from ..etm_functions.polynomial import PolynomialFunction
from ..etm_functions.jumps import JumpFunction
from ..visualization.plot_fields import plot_velocity_field
from ..visualization.field_plot import FocalMechanism
from ...dbConnection import Cnn
from ...pyDate import Date
from ...Utils import stationID



def decay_weight(component: dict, epoch: float, cumulative: bool,
                 validity: Optional[float]) -> Optional[float]:
    """What a postseismic field is multiplied by at `epoch`: the rate A / (tau + dt), or the
    displacement accumulated since max(validity date, onset); None before the onset.
    Shared by the values (postseismic_combined) and their uncertainty
    (FieldCovariance.sigma), so the two cannot disagree."""
    dt = epoch - component['onset']
    if dt <= 0:
        return None
    tau = component['relaxation']
    if not cumulative:
        return 1.0 / (tau + dt)
    ref = max(validity, component['onset']) if validity is not None else component['onset']
    return np.log(1.0 + dt / tau) - np.log(1.0 + (ref - component['onset']) / tau)


class FieldCovariance:
    """Per-point uncertainty of any weighted sum of fields, cross-field terms included.

    A sum F = sum_i w_i K_i p_i of fields (K_i the field's kernels, p_i its source stations'
    parameters) has variance sum_ij w_i w_j diag(K_i Cov(p_i, p_j) K_j^T) at each grid
    point. The diag(...) terms do not depend on the weights, so they are formed once for
    every pair of fields and a new epoch is only the weighted sum. The cross terms are not
    negligible: amplitudes of events close in time are strongly anti-correlated (-0.98 for
    the two 2016 events on the Ecuador stack), and that is exactly what makes their sum
    better determined than either alone.

    East/North and Up are propagated separately: nothing in the system couples them (the
    solution covariance between the two blocks is exactly zero), so Cov(E,U) = Cov(N,U) = 0.
    Everything is on the full interpolation grid; a seismic field contributes only on its
    own mask, as in postseismic_combined.
    """

    def __init__(self, stacker, fields: list):
        from .types import ConstraintType

        tp = stacker.total_parameters
        cov = stacker.covariance
        P = stacker.grids.points
        self.points = P
        blocks = []
        for f in fields:
            if f.kernels is None:
                blocks.append(None)
                continue
            ke, kn, ku = f.kernels
            if f.base_type == ConstraintType.INTERSEISMIC:
                rows = np.arange(P)
            else:
                mask_index = 0 if f.base_type == ConstraintType.COSEISMIC else 1
                rows = np.flatnonzero(stacker.grids.earthquake_masks[f.event.id][mask_index])
            c = f.kernel_columns
            blocks.append(dict(rows=rows, ke=ke, kn=kn, ku=ku,
                               cen=np.concatenate((c, c + tp)), cu=c + 2 * tp))

        # pair terms on the full grid, for every ordered pair whose masks overlap
        self.terms = {}
        for i, bi in enumerate(blocks):
            if bi is None:
                continue
            pos_i = np.full(P, -1)
            pos_i[bi['rows']] = np.arange(len(bi['rows']))
            for j, bj in enumerate(blocks):
                if bj is None:
                    continue
                common = bj['rows'][pos_i[bj['rows']] >= 0]
                if not len(common):
                    continue
                ri = pos_i[common]
                pos_j = np.full(P, -1)
                pos_j[bj['rows']] = np.arange(len(bj['rows']))
                rj = pos_j[common]
                c_en = cov[np.ix_(bi['cen'], bj['cen'])]
                c_u = cov[np.ix_(bi['cu'], bj['cu'])]
                te = bi['ke'][ri] @ c_en
                tn = bi['kn'][ri] @ c_en
                tu = bi['ku'][ri] @ c_u
                term = np.zeros((4, P))
                term[0, common] = np.einsum('ij,ij->i', te, bj['ke'][rj])   # E_i E_j
                term[1, common] = np.einsum('ij,ij->i', tn, bj['kn'][rj])   # N_i N_j
                term[2, common] = np.einsum('ij,ij->i', tu, bj['ku'][rj])   # U_i U_j
                term[3, common] = np.einsum('ij,ij->i', te, bj['kn'][rj])   # E_i N_j
                self.terms[(i, j)] = term

    def sigma(self, weights: dict) -> Tuple[np.ndarray, np.ndarray]:
        """(enu_sigma, enu_cov), both (3, points), of sum_i weights[i] * field_i. enu_cov rows
        are Cov(E,N), Cov(E,U), Cov(N,U), the layout the per-field panels use."""
        acc = np.zeros((4, self.points))
        for (i, j), term in self.terms.items():
            wi = weights.get(i); wj = weights.get(j)
            if wi is None or wj is None or wi == 0 or wj == 0:
                continue
            acc += (wi * wj) * term
        variance = np.clip(acc[:3], 0.0, None)
        enu_cov = np.vstack((acc[3], np.zeros(self.points), np.zeros(self.points)))
        return np.sqrt(variance), enu_cov

class DiagnosticsMixin:
    """Mixed into EtmStacker: read-only consumer of self.stations/self.fields/self.config."""

    def plot_grid_result(self, sigmas=False, output_file=None):

        input_names = [stationID(stn) for stn in self.stations]
        input_lon = [stn.lon for stn in self.stations]
        input_lat = [stn.lat for stn in self.stations]

        sparse_names = [stationID(stn) for stn in self.sparse_stations]
        sparse_lon = np.array([stn.lon for stn in self.sparse_stations])
        sparse_lat = np.array([stn.lat for stn in self.sparse_stations])
        n_sparse = len(self.sparse_stations)

        available_fields, station_data, sparse_data, grid_lon, grid_lat, fields, fcovar = \
            [], [], [], [], [], [], []
        # Parallel to `fields`: the uncertainty view of the same panel, or None where
        # there is not one. The checkbox switches between the two without rebuilding.
        sigma_data = []
        field_units = []

        # Per-panel caption, appended alongside each entry below so it keys off the field
        # object rather than its label -- the coseismic and postseismic panels for one
        # event share an event id, and only the postseismic amplitudes are entangled. The
        # caption goes on the figure rather than in the field selector because the
        # selector is already the width of its longest event label.
        entangled = self.postseismic_entanglement() if not sigmas else {}
        field_notes = []
        # Also per panel: the event's beachball, None for a panel of no single event; and
        # whether to draw arrows at the full stations
        focal_mechanisms = []
        station_vectors = []
        # And which full stations define the field, coloured on its panel: the interseismic
        # sources (is_interseismic, re-decided by every solve, ADR-0013); None elsewhere
        interseismic_sources = (np.array([stn.is_interseismic for stn in self.stations], dtype=bool),
                                'interseismic source')
        station_sources = []
        # And the selector group: per-event panels are grouped by kind and reached
        # through the event list, so the selector does not list every event twice
        field_groups = []

        # Uncertainty of any weighted sum of fields, cross-field covariance included: the
        # per-event postseismic panels below and the epoch panels further down. The pair
        # terms are formed once, each panel or slider move is a weighted sum. Built only
        # when there is a postseismic field to sum.
        field_cov = (FieldCovariance(self, self.fields)
                     if any(f.base_type == ConstraintType.POSTSEISMIC for f in self.fields)
                     else None)

        postseismic = []
        for ifield in self.fields:
            if ifield.base_type == ConstraintType.POSTSEISMIC:
                if ifield.event.id in postseismic:
                    # field already in
                    continue

            parameters = np.zeros((3, len(self.stations)))
            station_data.append(parameters)
            sparse_params = np.full((3, n_sparse), np.nan)
            available_fields.append(ifield.description)
            hit = (entangled.get(ifield.event.id)
                   if ifield.base_type == ConstraintType.POSTSEISMIC else None)
            field_notes.append(
                f'not separately determined: r = {hit[0]:+.2f} with {hit[1]}  '
                f'-- read the Postseismic rate panel instead'
                if hit else None)
            focal_mechanisms.append(None if ifield.base_type == ConstraintType.INTERSEISMIC
                                    else self._focal_mechanism(ifield.event))
            station_vectors.append(True)
            station_sources.append(interseismic_sources
                                   if ifield.base_type == ConstraintType.INTERSEISMIC else None)
            field_groups.append(self._selector_group(ifield))
            lon, lat = ifield.get_interpolation_grid_geographic()
            grid_lon.append(lon)
            grid_lat.append(lat)
            # A postseismic panel is the sum over the event's relaxations, so its
            # uncertainty is the same weighted sum's (postseismic_panel_sigma), not one
            # relaxation's unscaled sigma.
            if ifield.base_type == ConstraintType.POSTSEISMIC:
                panel_sigma, panel_covar = self.postseismic_panel_sigma(field_cov, ifield.event)
            else:
                panel_sigma, panel_covar = ifield.enu_sigma, ifield.enu_covar
            sigma_data.append(panel_sigma)
            fcovar.append(panel_covar)
            # The interseismic field is a rate; a coseismic offset and a postseismic
            # amplitude are displacements.
            field_units.append('mm/yr' if ifield.base_type == ConstraintType.INTERSEISMIC
                               else 'mm')
            if sigmas:
                # do not plot data from stations in uncertainty mode
                fields.append(panel_sigma)
            else:
                if ifield.base_type == ConstraintType.POSTSEISMIC:
                    r_field = 0
                    for f in [ff for ff in self.fields if ff.base_type == ConstraintType.POSTSEISMIC]:
                        if ifield.event == f.event:
                            cols, keep = self._parameter_columns(f)
                            dt_weight = self.postseismic_panel_weight(f)
                            r_field += f.enu_field * dt_weight
                            # assign values to where they belong
                            parameters[:, cols] += f.constrained_parameters[:, keep] * dt_weight
                            # predicted value at each sparse station (summed across relaxations)
                            for k, stn in enumerate(self.sparse_stations):
                                vals, _ = f.get_values_at_station(stn)
                                if vals is not None:
                                    if np.isnan(sparse_params[:, k]).all():
                                        sparse_params[:, k] = 0.0
                                    for j in range(3):
                                        sparse_params[j, k] += vals[j][0] * dt_weight
                    # append postseismic field to keep track of which earthquakes were processed already
                    postseismic.append(ifield.event.id)
                    fields.append(r_field)
                else:
                    cols, keep = self._parameter_columns(ifield)
                    # assign values to where they belong
                    parameters[:, cols] = ifield.constrained_parameters[:, keep]
                    fields.append(ifield.enu_field)

                    value_idx = 1 if ifield.base_type == ConstraintType.INTERSEISMIC else 0
                    for k, stn in enumerate(self.sparse_stations):
                        vals, _ = ifield.get_values_at_station(stn)
                        if vals is not None:
                            for j in range(3):
                                sparse_params[j, k] = vals[j][value_idx]

            sparse_data.append(sparse_params)

        # More panels evaluated at one epoch: every event's postseismic contribution summed,
        # as a rate and as a cumulative displacement, and the total displacement. See
        # postseismic_combined for why the sums are the views to read rather than the
        # per-event panels above. All follow the epoch slider, so they are recomputed
        # through epoch_callback below.
        epoch_indices, epoch_limits, epoch_callback = [], None, None
        epoch_marks = set()
        if not sigmas:
            components = self._postseismic_components(n_sparse)
            epoch_limits = self.postseismic_epoch_limits(components)
            epoch_marks = {c['onset'] for c in components}

            # The total is measured from the validity date, so it needs one and needs the
            # slider to reach back to it. When the earliest postseismic onset precedes the
            # validity date the slider already starts there; otherwise this extends it.
            validity = grid_system.model_start_date(self.stations)
            last = self.postseismic_rate_epoch()
            totals = None
            if validity is not None and last is not None and validity < last:
                totals = self._total_components(n_sparse)
                epoch_limits = (validity, last)
                epoch_marks |= {c['onset'] for c in totals['coseismic']}

            if epoch_limits is not None:
                epoch0 = epoch_limits[1]
                mode_by_index = {}
                if field_cov is None:
                    # a total-displacement panel without any postseismic field
                    field_cov = FieldCovariance(self, self.fields)

                def add_epoch_panel(mode, name, f_, p_, s_, unit, note=None, arrows=True):
                    sig_, cov_ = self.epoch_sigma(field_cov, components, totals, epoch0, mode)
                    mode_by_index[len(available_fields)] = mode
                    epoch_indices.append(len(available_fields))
                    available_fields.append(name)
                    fields.append(f_)
                    station_data.append(p_)
                    sparse_data.append(s_)
                    grid_lon.append(self.grids.interpolation_geographic[0])
                    grid_lat.append(self.grids.interpolation_geographic[1])
                    fcovar.append(cov_)
                    sigma_data.append(sig_)
                    field_units.append(unit)
                    field_notes.append(note)
                    focal_mechanisms.append(None)
                    station_vectors.append(arrows)
                    station_sources.append(None)
                    field_groups.append(None)

                for mode, name in (('rate', 'Postseismic rate'),
                                   ('cumulative', 'Postseismic cumulative')):
                    cumulative = mode == 'cumulative'
                    f_, p_, s_, used = self.postseismic_combined(components, epoch0, cumulative)
                    if not used:
                        continue
                    add_epoch_panel(mode, name, f_, p_, s_, 'mm' if cumulative else 'mm/yr')

                if totals is not None:
                    # No arrows at the stations: a station's total is the sum of its own
                    # parameters, so it holds only the events its record saw. Two stations
                    # metres apart then disagree -- ecu.qui1 carries the 2016 Pedernales
                    # offset and ecu.qui2, which started after it, does not -- and the pair
                    # reads as the model failing when it is the stations' histories that
                    # differ. The field has every event at every point.
                    f_, p_, s_ = self.total_displacement(components, totals, epoch0)
                    add_epoch_panel('total', 'Total displacement', f_, p_, s_, 'mm',
                                    note=f'since the model validity date, '
                                         f'{Date(fyear=validity).yyyyddd()}: interseismic '
                                         f'+ coseismic + postseismic',
                                    arrows=False)

                def epoch_callback(field_index, epoch, _c=components, _t=totals,
                                   _m=mode_by_index, _fc=field_cov):
                    """Recompute one epoch-dependent panel and its uncertainty; called by
                    the epoch slider. Returns (field, stations, sparse, sigma, covariance)."""
                    mode = _m[field_index]
                    if mode == 'total':
                        f_, p_, s_ = self.total_displacement(_c, _t, epoch)
                    else:
                        f_, p_, s_, _u = self.postseismic_combined(_c, epoch, mode == 'cumulative')
                    sig_, cov_ = self.epoch_sigma(_fc, _c, _t, epoch, mode)
                    return f_, p_, s_, sig_, cov_

        # do the thing
        return plot_velocity_field(grid_lon, grid_lat, fields,
                                   np.array(input_lon), np.array(input_lat), station_data, input_names,
                                   self.plot_constrained_etm, available_fields, plot_sigmas=sigmas,
                                   covar=fcovar,
                                   sparse_lon=sparse_lon, sparse_lat=sparse_lat,
                                   sparse_data=sparse_data, sparse_names=sparse_names,
                                   on_sparse_click=self.plot_constrained_sparse_etm if n_sparse > 0 else None,
                                   field_notes=field_notes,
                                   epoch_callback=epoch_callback,
                                   epoch_limits=epoch_limits,
                                   epoch_indices=epoch_indices,
                                   sigma_data=sigma_data,
                                   field_units=field_units,
                                   epoch_marks=sorted(epoch_marks)
                                   if not sigmas and epoch_limits else None,
                                   output_file=output_file,
                                   focal_mechanisms=focal_mechanisms,
                                   station_vectors=station_vectors,
                                   station_sources=station_sources,
                                   field_groups=field_groups)

    @staticmethod
    def _selector_group(ifield) -> Optional[Tuple[str, str]]:
        """(group, member label) of a field in the visualizer's selector, None for a field
        listed on its own. The member label is the same for an event's coseismic and
        postseismic panels, which is how switching groups stays on the same event; it
        carries no relaxation because the postseismic panel sums all of them."""
        if ifield.base_type not in (ConstraintType.COSEISMIC, ConstraintType.POSTSEISMIC):
            return None
        event = ifield.event
        group = 'Coseismic' if ifield.base_type == ConstraintType.COSEISMIC else 'Postseismic'
        return group, f'{event.date.yyyyddd()}  M{event.magnitude:.1f}  {event.id:.16}'

    def _focal_mechanism(self, event) -> Optional[FocalMechanism]:
        """The beachball for `event`'s panels, carrying the nodal plane the stacker uses.

        The coseismic and postseismic constraints of one event share a single
        FaultGeometry (see EarthquakeCatalogMixin._register_constraints), so any of them
        gives the plane.
        """
        if not event.strike:
            return None
        seismic = [c for key in (ConstraintType.COSEISMIC.value, ConstraintType.POSTSEISMIC.value)
                   for c in self.constraint_registry.constraints[key] if c.event.id == event.id]
        geometry = seismic[0].fault_geometry if seismic else None
        plane = geometry.plane if geometry is not None else None
        if plane is None:
            source, plane = None, 0
        else:
            source = geometry.plane_source
        # Drawn from the plane in use, not always plane 0: obspy traces the boundary of
        # the plane it is given, so the highlight then sits exactly on it.
        return FocalMechanism(
            lon=event.lon, lat=event.lat,
            strike=event.strike[plane], dip=event.dip[plane], rake=event.rake[plane],
            plane_source=source,
            coseismic=any(c.constraint_type == ConstraintType.COSEISMIC for c in seismic))

    def postseismic_entanglement(self, threshold: float = 0.5) -> dict:
        """event id -> (worst signed correlation, the other event's id), for postseismic
        amplitudes that are not separately determined.

        Two events close together in time have nearly collinear log(1 + dt/tau) columns
        over a given station's span, so their amplitudes trade off: the pair is well
        determined, each one alone is not. The correlation is read straight off the
        solved covariance, per station and component, and the median taken -- so this
        reports what the solution itself says about separability, not a guess from the
        event dates.

        Only pairs above `threshold` in absolute value are returned.
        """
        from .types import ConstraintType

        events = {f.event.id: f.event for f in self.fields
                  if f.base_type == ConstraintType.POSTSEISMIC}
        if len(events) < 2:
            return {}

        tp = self.solution.shape[1]
        cols = {}
        for event_id in events:
            per_station = {}
            for station in self.stations:
                for relax in self.config.relaxation:
                    col = station.get_postseismic_column(event_id, relax)
                    if col is not None:
                        per_station[(stationID(station), relax)] = int(np.atleast_1d(col)[0])
            cols[event_id] = per_station

        worst = {}
        ids = list(events)
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                shared = set(cols[a]) & set(cols[b])
                rs = []
                for key in shared:
                    for comp in range(3):
                        ga = cols[a][key] + comp * tp
                        gb = cols[b][key] + comp * tp
                        denom = self.covariance[ga, ga] * self.covariance[gb, gb]
                        if denom > 0:
                            rs.append(self.covariance[ga, gb] / np.sqrt(denom))
                if not rs:
                    continue
                r = float(np.median(rs))
                if abs(r) < threshold:
                    continue
                for one, other in ((a, b), (b, a)):
                    if one not in worst or abs(r) > abs(worst[one][0]):
                        worst[one] = (r, other)

        return worst

    def postseismic_rate_epoch(self) -> Optional[float]:
        """Decimal year the postseismic rate panel is evaluated at: the last epoch any
        station in the stack actually observed.

        Not datetime.now(): the model is a fit to data that ends here, and evaluating the
        rate past that is extrapolation the panel should not quietly present as a result.
        """
        last = [float(stn.etm.solution_data.time_vector.max())
                for stn in self.stations
                if stn.etm is not None and stn.etm.solution_data.time_vector.size]
        return max(last) if last else None

    def _postseismic_components(self, n_sparse: int) -> list:
        """Each postseismic field reduced to the pieces an epoch combination needs.

        Precomputed once so moving the epoch slider is a weighted sum over these rather
        than a re-interpolation: the sparse-station values in particular come from
        get_values_geo, which runs a griddata interpolation per station per field.
        """
        from .types import ConstraintType

        out = []
        for index, f in enumerate(self.fields):
            if f.base_type != ConstraintType.POSTSEISMIC:
                continue

            cols, keep = self._parameter_columns(f)
            sparse = np.full((3, n_sparse), np.nan)
            for k, stn in enumerate(self.sparse_stations):
                vals, _ = f.get_values_at_station(stn)
                if vals is None:
                    continue
                sparse[:, k] = [vals[j][0] for j in range(3)]

            out.append(dict(
                index=index,
                mask=self.grids.earthquake_masks[f.event.id][1],
                grid=f.enu_field,
                cols=cols, keep=keep,
                params=f.constrained_parameters,
                sparse=sparse,
                onset=f.event.date.fyear,
                relaxation=f.relaxation,
            ))
        return out

    def postseismic_combined(self, components: list, epoch: float, cumulative: bool):
        """Sum every event's postseismic contribution at one epoch.

        cumulative=False gives the rate, A / (tau + dt), i.e. d/dt of A log(1 + dt/tau),
        in the same units as the interseismic field. cumulative=True gives the
        displacement accumulated since each event's own onset, A log(1 + dt/tau).

        Either way the point is the summation. The per-event panels are not independently
        readable: amplitudes of events close in time are strongly anti-correlated -- on
        the Ecuador stack 2016-107 and 2016-139, 32 days apart, sit at -0.98 -- so each
        amplitude alone is a marginal quantity with a marginal uncertainty while only the
        combination is determined. At col.psto the two East amplitudes are -10.3 +/- 10.0
        and +1.6 +/- 9.4 mm, both consistent with zero, and their sum is 8.7 +/- 1.1 mm.
        Summing along the direction they trade off against each other is what makes the
        displayed quantity mean something.

        Returns (field, station_parameters, sparse_parameters, n_events_used).
        """
        total = np.zeros((3, self.grids.points))
        parameters = np.zeros((3, len(self.stations)))
        sparse_params = np.full((3, len(self.sparse_stations)), np.nan)
        used = 0
        blanked = 0

        # Cumulative displacement is measured FROM the model validity date, not from each
        # event's own onset. Before that epoch the network cannot determine a postseismic
        # level at all, and an event predating it comes out as a spatially uniform
        # amplitude -- a common mode the relative ties cannot resolve. Displaying the
        # accumulation from the onset therefore shows a constant offset the model never
        # knew: on the Ecuador stack usp0008ssb (1998.6) contributed -20 mm uniformly
        # across 33 stations. Referenced here it contributes only what it accumulated
        # AFTER the validity date, which is the slow tail of a log that had nearly
        # flattened -- the part the data can actually speak to.
        #
        # Events after the validity date are unaffected: their reference is their own
        # onset and the correction is log(1) = 0.
        validity = (grid_system.model_start_date(self.stations) if cumulative else None)

        for c in components:
            weight = decay_weight(c, epoch, cumulative, validity)
            if weight is None:
                continue
            used += 1

            # NaN-safe: a per-event field may be undefined at some grid points -- the
            # single-parameter model masks where the fault's shape would be extrapolated
            # past anything the stations sample, and masks a whole component when the
            # anchor cannot determine it. Those are honest blanks on that event's own
            # panel, but `+=` would propagate them into the SUM and blank the combined
            # field for every other event at the same point. usp0008ssb's vertical is
            # masked at all 676 of its grid points, which alone would have emptied the
            # cumulative Up panel.
            #
            # Summing them as zero is the right reading here: the total is what the model
            # contributes, and a masked event contributes nothing to it by construction.
            contribution = np.nan_to_num(c['grid'], nan=0.0, posinf=0.0, neginf=0.0)
            blanked += int(np.count_nonzero(~np.isfinite(c['grid'])))
            total[:, c['mask']] += contribution * weight
            parameters[:, c['cols']] += c['params'][:, c['keep']] * weight

            live = ~np.isnan(c['sparse'][0])
            if live.any():
                blank = np.isnan(sparse_params[0]) & live
                sparse_params[:, blank] = 0.0
                sparse_params[:, live] += c['sparse'][:, live] * weight

        if blanked:
            logger.info(f'postseismic sum at {epoch:.2f}: {blanked} undefined '
                        f'(event, grid point, component) value(s) contributed zero; the '
                        f'combined field understates the total there')

        # Blank the grid where the model does not reach yet. The station set grows over
        # time, so the region the field may be shown over grows with it: a point outside
        # the convex hull of the stations active at this epoch is extrapolation, and the
        # panel should not present it as a result. A single scalar start date cannot
        # express this -- on the Ecuador stack 0% of the grid is inside the hull at the
        # network's own start, 50% by 2015 and 92% by 2023 -- so the cut is made per
        # point. See GridSystem.validity_surface.
        surface = self.grids.validity_surface(self.stations)
        outside = ~(surface <= epoch)
        if outside.any():
            total[:, outside] = np.nan
            logger.info(f'postseismic sum at {epoch:.2f}: {int(outside.sum())} of '
                        f'{outside.size} grid point(s) are outside the station hull at '
                        f'this epoch and were blanked')

        return total, parameters, sparse_params, used

    def _total_components(self, n_sparse: int) -> dict:
        """The interseismic and coseismic fields reduced to what total_displacement needs.

        The counterpart of _postseismic_components, precomputed once for the same reason:
        moving the epoch slider is then a weighted sum, not a re-interpolation.
        """
        from .types import ConstraintType

        out = {'secular': [], 'coseismic': []}
        for index, f in enumerate(self.fields):
            if f.base_type == ConstraintType.POSTSEISMIC:
                continue
            interseismic = f.base_type == ConstraintType.INTERSEISMIC

            cols, keep = self._parameter_columns(f)
            # get_values_geo returns (0, velocity) for the interseismic field and
            # (offset,) for a coseismic one
            value_idx = 1 if interseismic else 0
            sparse = np.full((3, n_sparse), np.nan)
            for k, stn in enumerate(self.sparse_stations):
                vals, _ = f.get_values_at_station(stn)
                if vals is None:
                    continue
                sparse[:, k] = [vals[j][value_idx] for j in range(3)]

            entry = dict(index=index, grid=f.enu_field, cols=cols, keep=keep,
                         params=f.constrained_parameters, sparse=sparse)
            if interseismic:
                out['secular'].append(entry)
            else:
                entry.update(mask=self.grids.earthquake_masks[f.event.id][0],
                             onset=f.event.date.fyear)
                out['coseismic'].append(entry)
        return out

    def total_displacement(self, components: list, totals: dict, epoch: float):
        """Everything the model accumulates between the validity date and `epoch`.

        The interseismic velocity times the elapsed time, plus the coseismic offset of
        every event after the validity date and up to `epoch`, plus the postseismic
        displacement exactly as the cumulative panel computes it (postseismic_combined,
        which also references the validity date). An offset from before the validity date
        happened before the reference and is not part of the total. Seasonal terms are
        not interpolated by the stacker and are not included.

        Returns (field, station_parameters, sparse_parameters).
        """
        validity = grid_system.model_start_date(self.stations)
        # Already blanked (NaN) outside the station hull at `epoch`; adding to a NaN keeps
        # the blank, so the total is shown over exactly the same region.
        field, parameters, sparse_params, _ = self.postseismic_combined(components, epoch,
                                                                       cumulative=True)
        dt = epoch - validity
        for c in totals['secular']:
            # No nan_to_num: where the velocity is undefined the total is unknown, and
            # reading it as zero would understate it by years of secular motion.
            field += c['grid'] * dt
            self._add_station_terms(parameters, sparse_params, c, dt)

        for c in totals['coseismic']:
            if not validity < c['onset'] <= epoch:
                continue
            # A NaN inside an event's own mask is a blank on that event's panel; it
            # contributes nothing, as in postseismic_combined.
            field[:, c['mask']] += np.nan_to_num(c['grid'], nan=0.0, posinf=0.0, neginf=0.0)
            self._add_station_terms(parameters, sparse_params, c, 1.0)

        return field, parameters, sparse_params

    def epoch_weights(self, components: list, totals: Optional[dict], epoch: float,
                      mode: str) -> dict:
        """field index -> weight of that field in the epoch panel `mode` ('rate',
        'cumulative' or 'total') at `epoch`: the same weights postseismic_combined and
        total_displacement apply to the values."""
        validity = grid_system.model_start_date(self.stations)
        weights = {}
        for c in components:
            w = decay_weight(c, epoch, mode != 'rate', validity)
            if w is not None:
                weights[c['index']] = w
        if mode == 'total':
            for c in totals['secular']:
                weights[c['index']] = epoch - validity
            for c in totals['coseismic']:
                if validity < c['onset'] <= epoch:
                    weights[c['index']] = 1.0
        return weights

    def epoch_sigma(self, field_covariance: 'FieldCovariance', components: list,
                    totals: Optional[dict], epoch: float, mode: str):
        """(enu_sigma, enu_cov) of an epoch panel, blanked where its values are: outside
        the hull of the stations active at `epoch`."""
        sigma, cov = field_covariance.sigma(self.epoch_weights(components, totals, epoch, mode))
        outside = ~(self.grids.validity_surface(self.stations) <= epoch)
        sigma[:, outside] = np.nan
        cov[:, outside] = np.nan
        return sigma, cov

    @staticmethod
    def _add_station_terms(parameters: np.ndarray, sparse_params: np.ndarray,
                           component: dict, weight: float) -> None:
        """Add one component's station and sparse-station values, scaled by `weight`.

        A sparse station no component has reached stays NaN rather than reading as zero.
        """
        parameters[:, component['cols']] += component['params'][:, component['keep']] * weight
        live = ~np.isnan(component['sparse'][0])
        if live.any():
            blank = np.isnan(sparse_params[0]) & live
            sparse_params[:, blank] = 0.0
            sparse_params[:, live] += component['sparse'][:, live] * weight

    def postseismic_epoch_limits(self, components: list):
        """(start, last observed epoch) for the epoch slider, or None.

        The start is the model validity date, not the earliest onset. Before that epoch
        fewer than grid_system.MODEL_MIN_STATIONS stations have data, so no point is inside
        a station hull and no postseismic level is determined anywhere: an event there has
        at most one record spanning its onset, and the ties between stations are purely
        relative, so its amplitude comes out as a common mode nothing in the system can
        resolve. Letting
        the slider reach back into that window invites reading a cumulative displacement
        the model never claimed to know.

        Falls back to the earliest onset when there is no validity date (fewer than
        MODEL_MIN_STATIONS stations in the whole stack) or when it would leave no range
        at all.
        """
        last = self.postseismic_rate_epoch()
        onsets = [c['onset'] for c in components]
        if last is None or not onsets or min(onsets) >= last:
            return None

        start = min(onsets)
        validity = grid_system.model_start_date(self.stations)
        if validity is not None and start < validity < last:
            start = validity
        return start, last

    def postseismic_panel_weight(self, field) -> float:
        """Weight of one relaxation's field in its event's postseismic panel: the
        displacement log(1 + tau_max / tau) that relaxation accumulates over the longest
        configured relaxation, tau_max, after the onset. The panel's values and its
        uncertainty (postseismic_panel_sigma) both use it."""
        return float(np.log(1 + self.config.relaxation.max() / field.relaxation))

    def postseismic_panel_sigma(self, field_cov: Optional['FieldCovariance'], event):
        """(enu_sigma, enu_cov) of an event's postseismic panel, sum over the event's
        relaxations of postseismic_panel_weight * field, on the event's postseismic mask
        (the panel's own points).

        Propagated through FieldCovariance, so the covariance between the relaxations'
        amplitudes -- strongly negative where the data separate only their sum -- is
        included. A field without kernels (a session saved before they were kept) has no
        pair terms; then the relaxations are combined as if independent, from each one's
        own enu_sigma."""
        from .types import ConstraintType

        members = [(i, f) for i, f in enumerate(self.fields)
                   if f.base_type == ConstraintType.POSTSEISMIC and f.event == event]
        if field_cov is not None and all(f.kernels is not None for _, f in members):
            rows = np.flatnonzero(self.grids.earthquake_masks[event.id][1])
            sigma, cov = field_cov.sigma({i: self.postseismic_panel_weight(f)
                                          for i, f in members})
            return sigma[:, rows], cov[:, rows]

        variance = sum((self.postseismic_panel_weight(f) * np.asarray(f.enu_sigma)) ** 2
                       for _, f in members)
        covariance = sum(self.postseismic_panel_weight(f) ** 2 * np.asarray(f.enu_covar)
                         for _, f in members)
        return np.sqrt(variance), covariance

    def _parameter_columns(self, field) -> Tuple[np.ndarray, np.ndarray]:
        """Map a field's own parameter columns onto columns of self.stations.

        Returns (cols, keep): field.constrained_parameters[:, keep] belongs at
        parameters[:, cols]. Needed because constrained_parameters is indexed by
        field.constrain_stations -- which is constraint.station_list, i.e. constraining
        stations first and then the ones being constrained -- while the plot's own array
        is indexed by self.stations. A boolean np.isin mask was used here, which fills in
        self.stations order and therefore silently pairs each station's parameters with a
        different station's coordinates whenever the two orders differ.
        """
        position = {stationID(stn): k for k, stn in enumerate(self.stations)}
        cols, keep = [], []
        for k, stn in enumerate(field.constrain_stations):
            column = position.get(stationID(stn))
            if column is not None:
                cols.append(column)
                keep.append(k)

        return np.array(cols, dtype=int), np.array(keep, dtype=int)

    def _run_constrained_etm(self, cnn: Cnn, stn, constraints, folder=None, catch_errors=False,
                             validity_date=None):
        """
        Shared by plot_constrained_etm and plot_constrained_sparse_etm: build an ETM for
        `stn` with `constraints` installed (the stacked solution, or for a sparse station
        the interpolated field), run it, and plot it.

        validity_date (fyear), when given, windows the fit to epochs from that date on --
        see constraints/sparse.station_validity_date. Plotting the full span including
        pre-validity epochs is exactly how you'd confirm the model doesn't -- and isn't
        expected to -- explain a sparse station before the full-station network itself
        had enough data; this windows the diagnostic to the span it's actually meant to
        cover.
        """
        etm_config = etm_builder.apply_config(self.config, stn.network_code, stn.station_code, cnn)
        etm_config.solution.solution_type = SolutionType.PPP
        etm_config.modeling.least_squares_strategy.constraints = constraints
        # add the prefit models that got removed from the ETM when we did the stack
        etm_config.modeling.prefit_models = copy.deepcopy(stn.etm.config.modeling.prefit_models)
        if validity_date is not None:
            tqdm.write(f' -- Windowing constrained ETM for {stationID(stn)} to {validity_date:.3f} onward '
                       f'(model validity: before then its location is outside the hull of the '
                       f'active full stations)')
            etm_config.modeling.data_model_window = [[validity_date, 9999.]]

        for const in etm_config.modeling.least_squares_strategy.constraints:
            par = ''
            for p in const.p.params:
                par += '[' + ' '.join([f'{a * 1000.:.2f}' for a in p.tolist()]) + '] '

            tqdm.write(f' -- Etm constrain: {const} {par}')

        if folder is None:
            etm_config.plotting_config.interactive = True
        else:
            etm_config.plotting_config.filename = folder

        etm_config.plotting_config.plot_show_outliers = True
        etm_config.plotting_config.plot_residuals_mode = True
        # Always RobustLeastSquares here, regardless of config.gls_for_all_stations: the
        # whole point of this diagnostic is to see how well the station's own data
        # matches the externally-imposed (network) constraint. A GLS fit's stochastic
        # signal is a collocation prediction built from the residuals against that
        # constraint -- it can't tell a real misfit (the constraint disagreeing with the
        # data) apart from genuine correlated noise, so it smooths right over exactly
        # the disagreement this plot exists to show. RLS has no stochastic signal, so the
        # residuals plotted are a direct, untouched measure of that disagreement.
        etm_config.modeling.least_squares_strategy.adjustment_model = AdjustmentModels.ROBUST_LEAST_SQUARES
        # The constraints are the stack's solution and must be reproduced, not traded
        # against the station's data: each weighs REFIT_CONSTRAINT_RATIO times the data's
        # own information on its parameter. With sigma-based weights (capped at 1e8) the
        # data won -- on the Ecuador stack the velocity constraint carried 0.0001-0.003 of
        # the data's weight, and refit velocities were 0.3-2 mm/yr off the stacked ones.
        etm_config.modeling.least_squares_strategy.constraint_data_ratio = REFIT_CONSTRAINT_RATIO
        etm = EtmEngine(etm_config, cnn=cnn, silent=True)

        # deactivate mechanical jumps
        etm_builder.deactivate_mechanical_jumps(etm)
        # ...and drop the geophysical jumps the stack has nothing to say about, which a
        # config-driven rebuild re-admits -- see sync_geophysical_jumps.
        etm_builder.sync_geophysical_jumps(etm, constraints)

        if catch_errors:
            try:
                etm.run_adjustment(cnn=cnn, try_save_to_db=False, try_loading_db=False)
                etm.plot()
            except Exception as e:
                tqdm.write(f'Could not fit constrained ETM for {stationID(stn)}: {e}')
        else:
            etm.run_adjustment(cnn=cnn, try_save_to_db=False, try_loading_db=False)
            etm.plot()

        print('(EtmStacker) > ', end='', flush=True)

    def plot_constrained_etm(self, station_index, folder=None):
        cnn = Cnn('gnss_data.cfg')
        stn = self.stations[station_index]
        tqdm.write(f'Estimating constrained etm for {stationID(stn)}')
        self._run_constrained_etm(cnn, stn, stn.etm_constraints, folder, catch_errors=False)

    def plot_constrained_sparse_etm(self, sparse_station_index, folder=None):
        cnn = Cnn('gnss_data.cfg')
        stn = self.sparse_stations[sparse_station_index]
        tqdm.write(f'Estimating constrained etm for sparse station {stationID(stn)}')
        validity_date = sparse_constraint.station_validity_date(self, stn)
        self._run_constrained_etm(cnn, stn, self._build_sparse_etm_constraints(stn), folder,
                                  catch_errors=True, validity_date=validity_date)

    @staticmethod
    def _sanitize_sigma(sigma):
        """Replace NaN/negative sigmas with 1e-4 (cap floor)."""
        if np.isnan(sigma) or sigma <= 0:
            return 1e-4
        return sigma

    def _build_sparse_etm_constraints(self, stn):
        col = [1, 0, 2]
        MULT = 100
        constraints = []

        # Velocity from the interseismic field
        for ifield in self.fields:
            if ifield.base_type == ConstraintType.INTERSEISMIC:
                vals, sigs = ifield.get_values_geo(stn.lon, stn.lat)
                if vals is not None:
                    poly = PolynomialFunction(stn.etm.config)
                    for j in range(3):
                        poly.p.params[j][1] = vals[col[j]][1]
                        poly.p.sigmas[j][1] = self._sanitize_sigma(sigs[col[j]][1] / MULT)
                    constraints.append(poly)
                break

        # Coseismic and postseismic from earthquake fields
        for event in self.earthquakes:
            jump = stn.etm.jump_manager.get_geophysical_jump(event.id)
            if not (jump and jump.fit):
                continue

            jc = JumpFunction(stn.etm.config, time_vector=np.array([0]),
                              date=jump.date, jump_type=jump.p.jump_type, fit=False)

            if jump.p.jump_type < JumpType.POSTSEISMIC_ONLY:
                for ifield in self.fields:
                    if (ifield.base_type == ConstraintType.COSEISMIC and
                            ifield.event.id == event.id):
                        vals, sigs = ifield.get_values_unmasked(stn.lon, stn.lat)
                        if vals is not None:
                            for j in range(3):
                                jc.p.params[j][0] = vals[col[j]][0]
                                jc.p.sigmas[j][0] = self._sanitize_sigma(sigs[col[j]][0] / MULT)
                        break

            for relax in self.config.relaxation:
                idj = jump.get_relaxation_cols(relax, False)
                if not idj:
                    continue
                for ifield in self.fields:
                    if (ifield.base_type == ConstraintType.POSTSEISMIC and
                            ifield.event.id == event.id and
                            ifield.relaxation == relax):
                        vals, sigs = ifield.get_values_unmasked(stn.lon, stn.lat)
                        if vals is not None:
                            for j in range(3):
                                jc.p.params[j][idj] = vals[col[j]][0]
                                jc.p.sigmas[j][idj] = self._sanitize_sigma(sigs[col[j]][0] / MULT)
                        break

            # tie any unconstrained parameters to zero
            for j in range(3):
                nan_mask = np.isnan(jc.p.params[j])
                if np.any(nan_mask):
                    jc.p.params[j][nan_mask] = 0.0
                    jc.p.sigmas[j][nan_mask] = 1e-4

            constraints.append(jc)

        return constraints
