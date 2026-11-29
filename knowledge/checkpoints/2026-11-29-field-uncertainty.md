# Field uncertainties: fix the propagation, and propagate to the slider panels

- **Date:** 2026-11-29
- **Branch:** stacker_role_selection

## Summary

Field sigmas were too small in some places and impossible in others: horizontal 0.1-0.4 mm
for fields built from stations at 1-5 mm, and vertical up to 75 m. The cause was the
propagation formula in `predict_seismic_deformation`, which mixed two spaces. It is now
`K C K^T`, which is consistent. The summed slider panels (postseismic rate, postseismic
cumulative, total displacement) now carry an uncertainty that includes the cross-event
covariance. For the cumulative and total panels it is the uncertainty of the displacement
between the slider's start and the chosen date.

## The defect

The seismic field is `K @ p`, with K the grid prediction kernels (station values to grid)
and p the source stations' parameters. Its covariance was computed as
`K @ inv(a.T @ inv(C) @ a) @ K.T`, with `a` the dislocation model's Green's-function matrix.
The inner matrix is the covariance of the *body forces*, but K maps station *values*, not
forces, so the two are in different spaces. The result scaled with whatever `a` did: too
small where its norm is large, exploding where it is near-singular (through `pinv`). The
interseismic path already used `K C K^T`.

Measured on the Ecuador pickle (stale; used only as a fixed input), per field:

| | reported before | `K C K^T` |
|---|---|---|
| postseismic, horizontal median | 0.1-0.4 mm | 0.8-3.1 mm |
| postseismic, vertical max | up to 4.4 m (Pedernales) | 2.5-18.9 mm |
| coseismic, vertical max | up to 75 m (us2000jlfv) | 2.4-7.4 mm where the sources are determined |
| sigma next to a station / that station's own | not meaningful | 0.8-0.95 |

The last row is the check that the new numbers are right: an exact interpolant passes
through its stations, so its sigma there should be the station's.

## What changed

- `GridSystem.propagate_field_covariance(ke, kn, ku, covar)`: `K C K^T`, forming only the
  per-point variances and the E-N, E-U, N-U covariances, never the (3M, 3M) matrix (600 MB
  on the full grid). Used by `interpolate_field` and `predict_seismic_deformation`. Both
  now return their kernels as a fourth value, and both order `enu_cov` as Cov(E,N), Cov(E,U),
  Cov(N,U); `interpolate_field` used to put N-U second. The only consumer reads row 0.
  `_clipped_variance` and the stale dislocation-model inputs are gone.
- `EtmStackerField.kernels` / `kernel_columns`: the kernels and the global solution columns
  of the sources.
- `diagnostics.FieldCovariance`: for every ordered pair of fields, `diag(K_i Cov(p_i, p_j)
  K_j^T)` on the full grid, formed once when the plot opens; a panel at an epoch is the
  weighted sum. East/North and Up are propagated separately; the solution covariance
  between the two blocks is exactly zero.
- `diagnostics.decay_weight` is now the single weight function for both the values
  (`postseismic_combined`) and the uncertainty; `epoch_weights` / `epoch_sigma` give a
  panel's weights and its sigma, blanked where the values are.
- `FieldVisualizer`: an epoch callback may return (field, stations, sparse, sigma, cov).
  `update_epoch` stores the last two. The sigma view of an epoch panel has its own colour
  lock (`_locked_sigma*`), so its growth along the slider shows instead of being rescaled
  away. The field locks no longer apply to a sigma view in magnitude mode.

## Tests executed and results

On the Ecuador pickle:

- `FieldCovariance` with one field at weight 1 reproduces that field's own sigma to 2.3e-16.
- The weights reproduce the values the panels display, to 1.7e-16 (rate, cumulative and
  total, at 2015.0 and 2026.54).
- Monte Carlo: 3000 draws from the solution covariance, the summed fields formed, at 300
  visible grid points per case. The empirical scatter matches the analytic sigma to a median
  of 0.8-1.0% (95th percentile 2.2-2.5%), against ~1.3% expected sampling error. Cov(E,N)
  correlates at 0.97-1.00.
- Rendered: the Pedernales postseismic uncertainty (smooth, 0-5 mm horizontal, up to 16 mm
  vertical, smallest at the resolving stations) and the total displacement uncertainty at
  2015.0 and 2026.54.
- `test_postseismic_roles.py` + `test_com_cli_help.py`: 59 passed, 5 skipped. Nothing in
  `geode/tests` exercises these modules. pyflakes: no new warnings.

## Known issues / limitations

- **The total displacement uncertainty is large, and correctly so.** Median 9.5 mm
  horizontal at 2015.0, 101 mm at 2026.54, peaking at about 1.1 m in northern Ecuador and
  southern Colombia. It comes from five coseismic fields (2012, 2013, both 2016 events,
  2019) that interpolate exactly through ecu.qui1, col.popa and col.cali. Their offsets are
  undetermined by their own data (gaps at the onset), and the coseismic tie is 1 m, so
  their posterior sigma is 0.4-0.9 m. Removing that needs a model change, not a propagation
  change: don't use undetermined stations as sources, or tighten the coseismic tie for
  them. See `checkpoints/2026-11-29-okada-reassessment.md`, recommendation 1.
- **Residual overconfidence is a constraint-sigma question.** The fields inherit their
  sources' posterior sigmas, and a station that takes its postseismic amplitude from the
  field is tied to it at 3 mm, while the leave-one-out prediction error for events with
  signal is 13-25 mm (same checkpoint, finding 5 and recommendation 4).
- The ellipses on the total displacement sigma view are drawn at the field's arrow scale,
  so where the sigma is far larger than the field they cover the map.
- `FieldCovariance` adds about 80 MB and a few seconds when the plot opens.

## Next steps

1. Decide recommendation 1 of the Okada checkpoint; it is what would bring the total
   displacement uncertainty down to what the determined stations support.
2. Calibrate constraint sigmas against prediction error (recommendation 4).
