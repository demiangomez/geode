function out = stepwise_grid_search(gam, Gt, ht, Gb, lags, Sig, P, opt)
%STEPWISE_GRID_SEARCH  Periodic terms of the covariance fit by the stepwise grid
% search (Part 2, Section 7.2): candidates from a scan over a fixed grid of
% periods, fitted jointly, then removed one at a time (with re-entry) until every
% kept period passes the SNR threshold and the drop-one test.
%
%   out = stepwise_grid_search(gam, Gt, ht, Gb, lags, Sig, P, opt)
%
% INPUT
%   gam, Gt, ht, Gb, lags, Sig   as in pl_fit (Sig = covariance of gam at the fitted
%                                lags, from the unweighted power-law + white fit; held fixed)
%   P      pair_setup output up to Tmax (epochs, ETM matrix A and step-1 estimator K0)
%   opt    struct, optional fields:
%            snr_min    7        SNR threshold (signal-to-noise ratio, Section 7.1)
%            dchi2_min  2        smallest dchi2 of a candidate in the scan, and smallest
%                                drop-one dchi2 of a kept period in the joint fit
%            band       [0.2 4]  search band, cycles/yr (periods 1826 to 91 days)
%            over       5        grid spacing: resolution 1/Tmax divided by over
%            nugget_min 0        minimum white variance (mm^2) in every fit
%            cand       candidate columns from a previous call (out.cand) with the same
%                       epochs, ETM and band (saves projecting the grid again)
%
% Scan. For each period on the grid, dchi2(f) = drop in the Sigma-weighted misfit
% of the covariance fit when a projected cosine at that period (variance >= 0) is
% added. Linearized: with Sig = L L', the whitened misfit z = L^-1 (gam - D x) of
% the current NNLS fit, the whitened cosine column made orthogonal to the active
% columns and normalized, n_f: dchi2(f) = max(n_f' z, 0)^2 (equal to the NNLS
% refit within 2%). Candidates: the local maxima of dchi2(f) for the reference fit
% (power laws + white) with dchi2 >= dchi2_min (the band edges are not peaks).
%
% Selection. All candidates are fitted jointly. A period is kept if (a) its SNR,
% the variance it leaves after the ETM fit, w_P * kt_P(0), over the variance of the
% joint fit's power law + white (not projected) in one frequency-resolution bin
% around it, is >= snr_min, and (b) removing it raises chi2 by >= dchi2_min. The
% worst failing period (SNR first, then drop-one) and any with variance 0 are
% removed and the joint fit repeated until all pass. Then a rejected candidate that
% passes both tests when added to this set is put back (the best one first) and the
% removal repeated, so the result does not depend on the removal order.
%
% OUTPUT out: P_sel [d], f_sel [cycles/yr] (selected periods), fit (final pl_fit,
%   cosine columns last), Kc (N x m unprojected kernels of the selected periods),
%   snr (f, ratio, survive = kt(0) of the selected periods), cands (every candidate:
%   f [cycles/yr], dchi2 in the reference fit, outcome 'accepted' / 'snr' (below the
%   SNR threshold) / 'joint' (adds < dchi2_min to the joint fit) / 'zero' (variance 0),
%   snr and drop-one dchi2 when tested against the final set), fgrid [cycles/yr],
%   Tgrid / Tsteps (dchi2(f) for the reference fit / reference and final fit), steps
%   (1 = reference fit with its largest peak, 2 = final fit: f, T, thr, chi2, dof),
%   rank (f, T of the scan peaks, f_dropped, dropone), chi2dof0 / chi2dof
%   (reference / final fit), cand (grid columns, for opt.cand).

if nargin < 8, opt = struct(); end
def = struct('snr_min', 7, 'dchi2_min', 2, 'band', [0.2 4], 'over', 5, 'nugget_min', 0);
fn = fieldnames(def);
for i = 1:numel(fn), if ~isfield(opt, fn{i}), opt.(fn{i}) = def.(fn{i}); end, end

N = size(Gb, 1);  Tmax = P.Tmax;  k = lags(:) + 1;  K = numel(k);  nb = size(Gb, 2);
if isfield(opt, 'cand')
    fgrid = opt.cand.fgrid;  Kg = opt.cand.Kg;  Cg = opt.cand.Cg;
else
    df = 365.25 / Tmax / opt.over;
    f1 = opt.band(1);  if f1 <= 0, f1 = df; end
    f2 = min(opt.band(2), 365.25 / 2);                      % daily sampling: Nyquist = 0.5 cycles/day
    fgrid = (f1:df:f2)';
    Kg = cos(2 * pi * (0:N-1)' .* fgrid' / 365.25);       % unprojected candidates, N x F
    Cg = pair_projavg(P, Kg);                             % projected, (Tmax+1) x F
end
Pg = 365.25 ./ fgrid;
Lc = chol(Sig + 1e-10 * mean(diag(Sig)) * eye(K), 'lower');
Cw = Lc \ Cg(k, :);
st = @(sel) scan_stat(gam, Gt, ht, Gb, lags, Sig, Lc, Cw, Cg, k, sel, N, opt.nugget_min);

% reference fit and its candidates
r0 = st([]);
[pv, pi_] = peaks_sorted(r0.Tf);
if isempty(pv), pv = 0;  [~, pi_] = max(r0.Tf); end      % no interior peak at all
sel = pi_(pv(:) >= opt.dchi2_min)';  sel0 = sel;

% joint fit, removal, re-entry
E = @(sel) prune(sel, st, gam, Gt, ht, Gb, lags, Sig, Cg, N, nb, fgrid, opt);
[sel, rf, pr, d1] = E(sel);
seen = {sort(sel)};  nadd = 0;                             % guard against re-entry cycles
while nadd < 2 * numel(sel0) + 2
    rej = setdiff(sel0, sel, 'stable');  best = [];  bestd = -inf;
    for r = rej
        [ok, pr_r, d1_r] = test_add(sel, r, rf, st, Cg, nb, fgrid);
        if ok && pr_r >= opt.snr_min && d1_r >= opt.dchi2_min && d1_r > bestd, best = r;  bestd = d1_r; end
    end
    if isempty(best), break, end
    [sel, rf, pr, d1] = E([sel, best]);
    nadd = nadd + 1;
    if any(cellfun(@(x) isequal(x, sort(sel)), seen)), break, end   % set seen before: stop
    seen{end + 1} = sort(sel); %#ok<AGROW>
end

% every candidate: accepted ones with their final values; rejected ones tested against the final set
oc = cell(numel(sel0), 1);  cp = nan(numel(sel0), 1);  cd = nan(numel(sel0), 1);
for a = 1:numel(sel0)
    ia = find(sel == sel0(a), 1);
    if ~isempty(ia), oc{a} = 'accepted';  cp(a) = pr(ia);  cd(a) = d1(ia);  continue, end
    [ok, cp(a), cd(a)] = test_add(sel, sel0(a), rf, st, Cg, nb, fgrid);
    if ~ok, oc{a} = 'zero';  elseif cp(a) < opt.snr_min, oc{a} = 'snr';  else, oc{a} = 'joint'; end
end
[~, o_] = sort(r0.Tf(sel0), 'descend');
np = numel(pv);
out.P_sel    = Pg(sel);
out.f_sel    = fgrid(sel);
out.fit      = rf.fit;
out.Kc       = Kg(:, sel);
out.snr      = struct('f', fgrid(sel), 'ratio', pr, 'survive', Cg(1, sel)');
out.cands    = struct('f', fgrid(sel0(o_)), 'dchi2', r0.Tf(sel0(o_)), 'outcome', {oc(o_)}, 'snr', cp(o_), 'dropone', cd(o_));
out.fgrid    = fgrid;
out.Tgrid    = r0.Tf;
out.Tsteps   = [r0.Tf, rf.Tf];
out.steps    = struct('f', {fgrid(pi_(1)), NaN}, 'T', {pv(1), max(rf.Tf)}, 'thr', {opt.dchi2_min, NaN}, ...
                      'chi2', {r0.fit.ssr, rf.fit.ssr}, 'dof', {r0.dof, rf.dof});
out.rank     = struct('f', fgrid(pi_(1:np)), 'T', pv(1:np), 'f_dropped', fgrid(setdiff(sel0, sel)), 'dropone', d1);
out.chi2dof0 = r0.fit.ssr / r0.dof;
out.chi2dof  = rf.fit.ssr / rf.dof;
out.cand     = struct('fgrid', fgrid, 'Kg', Kg, 'Cg', Cg);
end

function r = scan_stat(gam, Gt, ht, Gb, lags, Sig, Lc, Cw, Cg, k, sel, N, nmin)
% NNLS fit with the cosines sel, and dchi2(f) for adding one more.
% With a white-noise floor nmin, the white column is free only above the floor.
Gc  = Cg(:, sel);
fit = pl_fit(gam, [Gt, Gc], ht, [Gb, zeros(N, numel(sel))], lags, Sig, nmin);
x   = [fit.w; fit.nugget];
D   = [Gt(k, :), Gc(k, :), ht(k)];
z   = Lc \ (gam(k) - D * x);
act = [fit.w; fit.nugget_free] > 0;
Q   = orth((Lc \ D(:, act)));
up  = Cw - Q * (Q' * Cw);
nu  = sqrt(sum(up.^2, 1));
ok  = nu > 1e-6 * sqrt(sum(Cw.^2, 1));                    % already-fitted periods drop out
nf  = zeros(size(Cw, 2), numel(k));  nf(ok, :) = (up(:, ok) ./ nu(ok))';
r   = struct('fit', fit, 'x', x, 'D', D, 'nf', nf, 'Tf', max(nf * z, 0).^2, 'dof', numel(k) - sum(act));
end

function [sel, rf, pr, d1] = prune(sel, st, gam, Gt, ht, Gb, lags, Sig, Cg, N, nb, fgrid, opt)
% Joint fit of the periods sel; remove the worst failing one (SNR below snr_min
% first, then drop-one dchi2 below dchi2_min, and any with variance 0) and refit,
% until all pass. pr, d1: final SNRs and drop-one dchi2.
rf = st(sel);
while ~isempty(sel) && any(rf.fit.w(nb+1:end) <= 0)
    sel = sel(rf.fit.w(nb+1:end) > 0);  rf = st(sel);
end
pr = [];  d1 = [];
while ~isempty(sel)
    d1 = inf(numel(sel), 1);
    for i = 1:numel(sel)
        si = sel([1:i-1, i+1:end]);
        fi = pl_fit(gam, [Gt, Cg(:, si)], ht, [Gb, zeros(N, numel(si))], lags, Sig, opt.nugget_min);
        d1(i) = fi.ssr - rf.fit.ssr;
    end
    pr = snr_ratio(rf, sel, Cg, nb, fgrid);
    badp = find(pr < opt.snr_min);  badd = find(d1 < opt.dchi2_min);
    if isempty(badp) && isempty(badd), break, end
    if ~isempty(badp), [~, j] = min(pr(badp));  i = badp(j); else, [~, j] = min(d1(badd));  i = badd(j); end
    sel(i) = [];  rf = st(sel);
    while ~isempty(sel) && any(rf.fit.w(nb+1:end) <= 0)
        sel = sel(rf.fit.w(nb+1:end) > 0);  rf = st(sel);
    end
    pr = [];  d1 = [];
end
end

function pr = snr_ratio(rf, sel, Cg, nb, fgrid)
% variance left after the ETM fit / power-law + white noise of the fit in one resolution bin
gn = rf.fit.g;  gn(1) = gn(1) + rf.fit.nugget;
pr = rf.fit.w(nb+1:end) .* Cg(1, sel)' ./ arrayfun(@(f) noise_bin(gn, f / 365.25), fgrid(sel));
end

function [ok, pr_r, d1_r] = test_add(sel, r, rf, st, Cg, nb, fgrid)
% Add candidate r to the set sel: its SNR and how much it adds to the joint fit.
r2 = st([sel, r]);  ok = r2.fit.w(end) > 0;
pr2 = snr_ratio(r2, [sel, r], Cg, nb, fgrid);  pr_r = pr2(end);
d1_r = rf.fit.ssr - r2.fit.ssr;
end

function v = noise_bin(g, f)
% Variance of stationary noise with covariance g (lags 0..N-1) in the band
% |freq - f| <= 1/(2N) and its mirror (circulant embedding of length 2N-2).
N = numel(g);  c = [g; g(N-1:-1:2)];  L = numel(c);  lam = real(fft(c));
fm = (0:L-1)' / L;  d = 1 / (2 * N);
v = sum(lam(abs(fm - f) <= d | abs(fm - (1 - f)) <= d)) / L;
end

function [v, idx] = peaks_sorted(d)
% Local maxima of d (interior points), sorted by height.
idx = find(d(2:end-1) > d(1:end-2) & d(2:end-1) >= d(3:end)) + 1;
[v, o] = sort(d(idx), 'descend');  idx = idx(o);
end
