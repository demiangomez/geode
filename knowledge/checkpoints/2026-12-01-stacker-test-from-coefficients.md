# ETM Stacker `test`/`overlay` from interpolation coefficients, validity window, nuisance removal

- **Date:** 2026-12-01
- **Branch:** stacker_role_selection

## Summary

The `test` and `overlay` shell commands of `com/EtmStacker.py` no longer read the display
grid. Each field's parameter at a station (interseismic velocity, coseismic offset,
postseismic decay amplitude) is computed from the interpolation coefficients the solve uses
to tie a station to the field, with a formal sigma propagated through the solution
covariance. Only data inside the model's validity window at the station are used. The
station's own nuisance terms (periodic terms, non-geophysical jumps, a constant) are
removed before the residuals are computed; `raw` turns that off.

## Files / modules affected

- `geode/etm/stacker/prediction.py` (new):
  - `predict_station_parameters`: per field, the K row from the constraint's
    `_build_k_matrix` (the call `constraints/sparse.build_fields` makes for a sparse
    station), times the solution. A stack station that carries the parameter is predicted
    leave-one-out: the co/postseismic tie row without its own -1 term; for the interseismic
    field the station and its co-located twins are removed from the sources (the
    interseismic ties do not leave the target out). Other locations use a parameterless
    `Station` at the point, predicted from all sources. A co/postseismic field applies when
    the stack station carries it, else when the point is in the event's region.
  - `station_validity_window`: start from `grid_system.validity_for_points` (hull buffered
    by `validity_buffer`), end from `postseismic_rate_epoch` (last epoch observed by the
    stack).
  - `fit_station_nuisance`: periodic terms and fitted non-geophysical jumps evaluated with
    the station's own ETM fit, plus a constant fitted to data minus model.
- `geode/etm/stacker/data_classes.py`: `EtmStackerField.in_region` (region check factored out
  of `get_values_geo`); `get_etm_function`/`eval` accept explicit parameter values; `eval`
  returns full-length rows when `JumpFunction.eval` returns a scalar 0 (event after the last
  epoch) or a component is NaN -- previously an object array that failed to broadcast.
- `com/EtmStacker.py`: `_station_prediction` shared by `do_test` and `do_overlay`;
  `_command_flags`, `_nuisance_summary`; `test [ts] [raw]`, `overlay [raw]`; per-station
  printout of predicted parameters (LOO flag, source count, sigma), epochs used/outside the
  window/outliers, nuisance terms removed, value range and RMS; `plot_overlay` takes a title.
- `knowledge/known-issues.md`: the grid_spacing entry no longer lists `do_test` as a grid
  consumer.

## Architectural decisions

- **Leave-one-out for stack stations**, so the test never hands a station's own estimate
  back as the prediction.
- **Nuisance amplitudes from the station's own fit, not refitted with the model held
  fixed.** The refit was implemented first and rejected: the jumps act as piecewise offsets
  that absorb trend misfit. At ecu.ljec (East flat, model +10 mm over 2009-2019) the
  refitted 2013 055 antenna jump put a 10 mm step into data that have none and the East RMS
  fell from 19.8 to 5.8 mm. Only the constant is fitted against the model.

## Tests executed and results

- `geode/tests/test_stacker_sources.py`, `test_stacker_update_weights.py`: 62 passed.
- `ecuador_paper.pkl`, `test`/`overlay` run through the CLI (DB access outside the sandbox):
  ecu.abec, col.abcc, igs.qui3, igs.qui4, ecu.ljec, ecu.qui2, igs.riop. Co/postseismic
  leave-one-out values match each station's own tied estimate to within ~0.05 mm where the
  ties are tight (e.g. abec 1998 decay -13.79 vs -13.78). ljec, qui2 and riop have their
  equipment jumps removed (2013 055, 2019 164; 2009 217; 2007 121, 2009 181).
- Overlay figures checked visually (saved through a patched `plt.show`).

## Known issues / limitations

- The interseismic vertical from the coefficients differs from the gridded field (known
  issue: the grid picks its own spline tension; the ties use 0.10).
- A station without a fitted equipment jump in its own ETM keeps any unrecorded offset:
  col.abcc Up drops about 25 mm across its 2021-2023 gap.
- igs.qui3/qui4 East residuals grow after reduction (RMS 16.5 -> 21.0 mm).
- `plot_darts` still drops residuals beyond 5x IQR of the horizontal magnitude.

## Follow-up: WRMS and normalized residuals

- `prediction.predict_station_sigma`: per-epoch model sigma, b(t)^T (R C R^T) b(t) over all
  fields, so the cross-covariances between fields that share sources are included (on
  ecu.ljec they lower the median sigma by about 25% against treating fields as
  independent). Bases centered over the epochs used, since the constant absorbs the
  constant part. `FieldPrediction.rows` keeps the coefficient rows for this.
- `test` prints, per station and over all stations: WRMS weighted by the station's own ETM
  `obs_sigmas`, median data and model sigma, the RMS of z = residual /
  sqrt(data sigma^2 + model sigma^2), and the percentage with |z| > 3.
- With the default robust least squares, `obs_sigmas` is the same for every inlier (the
  station's own post-fit scatter), so WRMS equals the AFTER RMS; it differs only for
  GLS/collocation fits. The normalized RMS is the informative number: about 1.0 at
  ecu.abec in every component; 5.1 East at igs.qui3, 3.9 East at ecu.ljec, 4.5 North at
  igs.riop, 2.9 North and Up at col.abcc. Checked: a single interseismic field gives
  sigma(t) = |t - mean t| * velocity sigma to 1e-13 mm.

## Follow-up (2026-12-02): reference ETM with the stack's events

- The station ETM `test` and `overlay` read data, outliers, nuisance terms and data sigmas
  from is now `prediction.build_reference_etm`: `etm_builder.apply_config` (every event in
  `earthquakes_cherry_picked`, collision checks off, the stack's relaxation), mechanical
  jumps fitted, every geophysical parameter tied to zero at
  `BaseConstraint.zero_tie_sigma` (1 m) through
  `etm_builder.build_zero_tie_constraints(etm, sigma)` (new argument; the stacker's own
  UNABLE_TO_FIT retry keeps 10 m), and always robust least squares. Reason: the
  standalone ETM (collision checks on) drops, downgrades or removes the events a station
  with few epochs cannot resolve, leaving their signal in the residuals, the nuisance
  terms and the data sigma.
- Robust, not GLS, even with `gls_for_all_stations`: the first version followed
  apply_config into NoiseCovarianceGLS, which at igs.qui3 North put a 10.6 +- 2.6 mm
  annual into the deterministic periodic terms and the opposite into its stochastic
  signal (robust: 2.3 +- 0.04 mm). Removing those periodic terms as nuisance put an
  11.6 mm annual into qui3's data, and the GLS sigma (9.2 mm) hid it in z. See
  known-issues.
- `prediction.reference_obs_sigma`: the robust fit's sigmas with the variance factor
  recomputed at dof = n_inliers - trace(H), H including the ties, since the fit's own
  dof adds one per constrained function and a loose tie removes no freedom.
- `test ref`: the stack residual time series and the data minus the reference ETM at the
  same epochs (`prediction.reference_residuals`) in two windows on the same scale
  (`plot_time_series(..., title, show)` returns the axes).
- Results (`ecuador_paper.pkl`): normalized RMS E/N/U ecu.abec 1.04/1.11/1.00,
  igs.qui3 5.12/0.83/1.22, ecu.ljec 3.98/3.20/1.15, igs.riop 1.11/4.40/0.75,
  col.abcc 1.05/3.20/3.01, ecu.stec (121 solutions) 0.92/1.06/0.95, ecu.onec (323)
  1.89/3.09/1.37. No true campaign station in this database's Ecuador region; at
  stec/onec the standalone ETM kept 0/1 geophysical jumps, the reference 9/10, and the
  data sigma barely changed (stec N 3.56 -> 3.26 mm).

## Follow-up (2026-12-02): outlier panels and the full reference time series

- `test ts` / `test ref`: one figure per station in the ETM's layout
  (`plot_station_residuals`, replacing the pooled `plot_time_series`): on the left the
  residuals at the inliers; on the right the data (nuisance removed) at every epoch
  inside the validity window with the stack's model on top, the reference ETM's
  outliers in cyan (columns share only the time axis). Pooled residuals of several stations read as
  a time series (qui3's East misfit dominated them); data and model side by side show
  where a residual comes from, e.g. qui3's 2016 107 East step: model -15 mm (LOO, 5
  sources), data about -75 mm. The 5x IQR filter the old plot applied silently is gone;
  `plot_darts` keeps its own.
- The outliers' residuals carry the same nuisance terms and constant as the inliers:
  `NuisanceFit.all_values` (every epoch, constant fitted over the epochs used);
  `_station_prediction` returns `window_residual` and `window_inlier`.
- `test ref` no longer plots the reference residuals at the stack's epochs; each
  station's reference ETM is plotted as the ETM plots itself (`etm.plot()`, interactive,
  outlier panel): full time series, model, jump lines and table, as
  `diagnostics._run_constrained_etm` does.
- Statistics unchanged (abec/qui3/stec same normalized RMS as above); 62 stacker tests
  pass. Seen in the plots: the reference ETM's formal velocity sigma is huge (qui3 East
  +- 1000 mm/yr, stec every component), the loose 1 m ties on events near or before the
  data start trading off against the velocity.

## Next steps

- Decide whether `plot_darts` should show rather than drop the large residuals.
