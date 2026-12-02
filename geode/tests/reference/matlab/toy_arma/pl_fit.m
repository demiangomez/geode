function fit = pl_fit(gam, Gt, ht, Gb, lags, Sig, nug_min)
%PL_FIT  Projected power-law basis fit (Method 1, docs/method1_projected_basis.pdf).
%
%   fit = pl_fit(gam, Gt, ht, Gb, lags)         unweighted
%   fit = pl_fit(gam, Gt, ht, Gb, lags, Sig)    weighted by Sig^-1 (GLS)
%   fit = pl_fit(gam, Gt, ht, Gb, lags, Sig, nug_min)   white variance >= nug_min
%
% INPUT
%   gam    (Tmax+1) x 1 empirical covariance of the step-1 residuals
%   Gt     (Tmax+1) x m projected basis, pair_projavg(P, Gb)    (data independent)
%   ht     (Tmax+1) x 1 projected white-noise column, pair_projavg(P, delta)
%   Gb     N x m unprojected basis, DCorrFn_PLN(N, alpha_j), lags 0..N-1
%   lags   K lags (days) used in the fit, e.g. 0:n_amp or a log-spaced subset
%   Sig    optional K x K covariance of gam at these lags (ecov_eval); the
%          system is whitened with its Cholesky factor before the NNLS
%   nug_min optional lower bound of the white-noise variance (mm^2, default 0),
%          imposed inside the fit: sig_n2 = nug_min + s with s >= 0, so the
%          other components adjust to it
%
% Solves [Gt ht] * [w; sig_n2] ~ gam over the given lags with w, sig_n2 >= 0
% (lsqnonneg), so C = sum w_j R_j + sig_n2 I is positive definite.
%
% OUTPUT fit: g (N x 1, unprojected colored covariance), w, nugget, sill, ssr,
%   nugget_free (= nugget - nug_min, the part above the floor; 0 = at the floor)

if nargin < 7 || isempty(nug_min), nug_min = 0; end
k    = lags(:) + 1;
D    = [Gt(k, :), ht(k)];
y    = gam(k) - nug_min * ht(k);
good = isfinite(y) & all(isfinite(D), 2);
D    = D(good, :);  y = y(good);
if nargin > 5 && ~isempty(Sig)
    Sig = Sig(good, good);
    Lc  = chol(Sig + 1e-10 * mean(diag(Sig)) * eye(size(Sig, 1)), 'lower');
    D   = Lc \ D;  y = Lc \ y;
end
[x, ssr] = lsqnonneg(D, y);

fit.w      = x(1:end-1);
fit.nugget = x(end) + nug_min;
fit.nugget_free = x(end);
fit.g      = Gb * fit.w;
fit.sill   = fit.g(1);
fit.ssr    = ssr;
end
