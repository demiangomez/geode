# ETM Stacker `test`/`overlay` from interpolation coefficients, validity window, nuisance removal

- **Date:** 2026-12-01
- **Branch:** stacker_role_selection (uncommitted at the time of writing)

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

## Next steps

- Report WRMS and residual/prediction-sigma statistics instead of value range.
- Decide whether `plot_darts` should show rather than drop the large residuals.
