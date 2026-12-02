function out = joint_harmonic_fit(gam, Gt, ht, Gb, lags, Sig, P, opt)
%JOINT_HARMONIC_FIT  Periodic terms of the covariance fit by the joint harmonic fit
% (Part 2, Section 7.4): candidate periods from the misfit spectrum, all fitted
% together as cosine kernels, kept when their signal-to-noise ratio (SNR) reaches
% the SNR threshold.
%
%   out = joint_harmonic_fit(gam, Gt, ht, Gb, lags, Sig, P, opt)
%
% INPUT   gam, Gt, ht, Gb, lags, Sig   as in pl_fit (Sig = covariance of gam at the
%                                      fitted lags, from the unweighted power-law +
%                                      white fit; held fixed)
%         P      pair_setup output up to Tmax (epochs, ETM matrix A, step-1 estimator)
%         opt    struct, optional fields:
%           snr_min     8      SNR threshold: a period is kept if its SNR >= snr_min
%           cand_ratio  1.5    candidates: peaks of the misfit-spectrum ratio R >= cand_ratio
%           cand_sep    2      candidates at least cand_sep / N cycles/day apart (strongest first)
%           cand_max    30     at most cand_max candidates
%           keep_min    0.5    skip a candidate of which the ETM absorbs more than 1 - keep_min
%                              (projected kernel at lag 0 < keep_min; e.g. annual, semiannual)
%           min_cycles  2      longest period searched = N / min_cycles days
%           p_min       91.3125  shortest period searched, days (4 cycles/yr)
%           pad         8      zero padding of the lag FFT
%           nugget_min  0      minimum white variance (mm^2) in every fit
%
% Steps (N = series length in days, frequencies in cycles/day):
%  1. Reference fit: power laws + white (Sigma-weighted NNLS, pl_fit).
%  2. Misfit spectrum of the reference fit: r(tau) = gam(tau) - fitted covariance,
%     tau = 1..Tmax; S(f) = 2 |FFT(r - mean r)| / Tmax (an oscillation s cos(2 pi f tau)
%     in the misfit gives a peak of height ~ s); R(f) = S(f) / sigma2_bin(f), with
%     sigma2_bin the variance of the fit's power law + white in one frequency bin.
%     Candidates: local maxima of R in the band with R >= cand_ratio, strongest first,
%     cand_sep / N apart, at most cand_max, skipping those the ETM absorbs.
%  3. Harmonic fit: power laws + white + one projected cosine kernel per candidate.
%     The frequency of each candidate with variance > 0 is refined (strongest first)
%     within +-1 bin (1/N): 6 trial shifts (+-1/3, +-2/3, +-1 bin), keeping the one
%     with the lowest chi2. A trial shift that lands within dsep = 1/(2 Tmax) of any
%     other frequency in the fit is skipped (no near-collinear columns), and so is one
%     that leaves less than keep_min of the sinusoid surviving the ETM fit (projected
%     kernel at lag 0 < keep_min: refinement must not move a candidate back onto the
%     frequencies the ETM's own periodic terms absorb, e.g. a candidate ~2/3 bin from
%     the annual refined onto it).
%  4. SNR of each candidate in that fit: w_P * kt_P(0) / sigma2_bin(f_P), with the
%     power law + white of the harmonic fit. Keep SNR >= snr_min (and variance > 0).
%  5. Refit power laws + kept cosines + white; a term with variance 0 drops out.
%  6. Final check: misfit spectrum against that model; every peak with R >= snr_min
%     more than half a bin from the kept periods and with projected kernel at lag 0
%     >= keep_min (the rule of step 2) is added; the added term with the
%     lowest SNR (or variance 0) is removed and the fit repeated until every added term
%     has SNR >= snr_min; the frequencies of the added terms are then refined as in 3.
%
% OUTPUT out:
%   P_sel [d], f_sel [cycles/yr]   selected periods
%   fit      final pl_fit (cosine columns last); Kc (N x m unprojected kernels), Cc (projected)
%   snr      SNR of each selected period in the final fit
%   fit0     reference fit; chi2dof0, chi2dof, dof0, dof (reference / final fit)
%   spec0    misfit spectrum of the reference fit (step 2): f [cycles/yr], S, sigma2_bin, R
%   cands    candidates of step 2: P [d], f [cycles/yr] (after refinement), f0 (before),
%            snr (in the harmonic fit,
%            step 4), outcome: 'accepted', 'below threshold', 'zero after refit'
%            (passed step 4, variance 0 in step 5), 'removed by final check' (passed
%            steps 4-5, variance 0 once the final check added periods),
%            'zero in harmonic fit'
%   harm     harmonic fit of step 3: fit (power law + white part), w (cosine variances)
%   check    final check: P_found, P_added [d] (found peaks, and added ones in the final
%            set), spec (f [cycles/yr], S, sigma2_bin, R)
%   n_skip   trial shifts skipped by the dsep guard (both refinements)

if nargin < 8, opt = struct(); end
def = struct('snr_min', 8, 'cand_ratio', 1.5, 'cand_sep', 2, 'cand_max', 30, 'keep_min', 0.5, ...
             'min_cycles', 2, 'p_min', 365.25 / 4, 'pad', 8, 'nugget_min', 0);
fn = fieldnames(def);
for i = 1:numel(fn), if ~isfield(opt, fn{i}), opt.(fn{i}) = def.(fn{i}); end, end

N = size(Gb, 1);  nb = size(Gb, 2);  Tmax = P.Tmax;  K = numel(lags);  kk = (2:Tmax + 1)';
Lf = opt.pad * 2^nextpow2(Tmax);  fr = (0:Lf/2)' / Lf;        % spectrum frequencies, cycles/day
inb = find(fr >= opt.min_cycles / N & fr <= 1 / opt.p_min);    % search band
dsep = 1 / (2 * Tmax);                                         % half a resolution bin
fitc = @(F, C) pl_fit(gam, [Gt, C], ht, [Gb, zeros(N, numel(F))], lags, Sig, opt.nugget_min);
snr  = @(fit, C, F) fit.w(nb+1:end) .* C(1, :)' ./ sigma2_bin(fit, F);

% 1-2: reference fit, candidates from its misfit spectrum
fit0 = pl_fit(gam, Gt, ht, Gb, lags, Sig, opt.nugget_min);
dof0 = K - sum([fit0.w; fit0.nugget_free] > 0);
[R0, S0, sb0] = misfit_ratio(gam, Gt * fit0.w + ht * fit0.nugget, fit0, kk, Lf, fr, inb);
ip = local_peaks(R0, inb, opt.cand_ratio);
[~, o] = sort(R0(ip), 'descend');  ip = ip(o);
fh = zeros(0, 1);
for i = ip(:)'
    if numel(fh) >= opt.cand_max, break, end
    if any(abs(fr(i) - fh) < opt.cand_sep / N), continue, end
    fh(end + 1, 1) = fr(i); %#ok<AGROW>
end
Ch = zeros(Tmax + 1, 0);  if ~isempty(fh), Ch = proj_cos(P, fh, N); end
keep = Ch(1, :)' >= opt.keep_min;  fh = fh(keep);  Ch = Ch(:, keep);  fh0 = fh;

% 3: harmonic fit, frequency refinement
fH = fitc(fh, Ch);  ns1 = 0;  ns2 = 0;
if ~isempty(fh)
    wq = fH.w(nb+1:end);  [~, ord] = sort(wq .* Ch(1, :)', 'descend');  ord = ord(wq(ord) > 0);
    [fh, Ch, fH, ns1] = refine_freqs(fh, Ch, ord, fitc, P, N, dsep, opt.keep_min);
end
wh = fH.w(nb+1:end);

% 4: SNR in the harmonic fit
qh = zeros(numel(fh), 1);  if ~isempty(fh), qh = snr(fH, Ch, fh); end
pass = qh >= opt.snr_min & wh > 0;

% 5: refit with the kept terms; variance-0 terms drop out
fc = fh(pass);  Cc = Ch(:, pass);  rf = fitc(fc, Cc);
while ~isempty(fc) && any(rf.w(nb+1:end) <= 0)
    k = rf.w(nb+1:end) > 0;  fc = fc(k);  Cc = Cc(:, k);  rf = fitc(fc, Cc);
end

% 6: final check on the misfit spectrum against the full model
[R, S, sb] = misfit_ratio(gam, [Gt, Cc] * rf.w + ht * rf.nugget, rf, kk, Lf, fr, inb);
fx = fr(local_peaks(R, inb, opt.snr_min));
if ~isempty(fc), fx = fx(all(abs(fx - fc') > dsep, 2)); end
Cx = zeros(Tmax + 1, 0);  if ~isempty(fx), Cx = proj_cos(P, fx, N); end
kx = Cx(1, :)' >= opt.keep_min;  fx = fx(kx);  Cx = Cx(:, kx);   % the rule of step 2: skip what the ETM absorbs
fc5 = fc;  fxa = zeros(0, 1);
if ~isempty(fx)
    F2 = [fc; fx];  C2 = [Cc, Cx];  r2 = fitc(F2, C2);  isx = [false(numel(fc), 1); true(numel(fx), 1)];
    [F2, C2, r2, isx] = prune_added(F2, C2, r2, isx, snr, fitc, nb, opt.snr_min);   % variance > 0 and SNR >= snr_min
    if any(isx), [F2, C2, r2, ns2] = refine_freqs(F2, C2, find(isx)', fitc, P, N, dsep, opt.keep_min); end
    fxa = F2(isx);  fc = F2;  Cc = C2;  rf = r2;
end

% outputs
qf = zeros(numel(fc), 1);  if ~isempty(fc), qf = snr(rf, Cc, fc); end
oc = repmat({'below threshold'}, numel(fh), 1);  oc(pass) = {'zero after refit'};
for i = 1:numel(fh)
    if any(abs(fc - fh(i)) < 1e-12), oc{i} = 'accepted';
    elseif any(abs(fc5 - fh(i)) < 1e-12), oc{i} = 'removed by final check'; end
end
oc(wh <= 0) = {'zero in harmonic fit'};
dofF = K - sum([rf.w; rf.nugget_free] > 0);
out.P_sel = 1 ./ fc;  out.f_sel = fc * 365.25;  out.fit = rf;  out.snr = qf;
out.Kc = cos(2 * pi * (0:N-1)' * reshape(fc, 1, []));  out.Cc = Cc;
out.fit0 = fit0;  out.chi2dof0 = fit0.ssr / dof0;  out.chi2dof = rf.ssr / dofF;  out.dof0 = dof0;  out.dof = dofF;
out.cands = struct('P', 1 ./ fh, 'f', fh * 365.25, 'f0', fh0 * 365.25, 'snr', qh, 'outcome', {oc});
out.spec0 = struct('f', fr * 365.25, 'S', S0, 'sigma2_bin', sb0, 'R', R0);
out.harm  = struct('fit', struct('w', fH.w(1:nb), 'nugget', fH.nugget, 'nugget_free', fH.nugget_free, 'g', fH.g, ...
                   'sill', fH.g(1), 'ssr', fH.ssr), 'w', wh);
out.check = struct('P_found', 1 ./ fx, 'P_added', 1 ./ fxa, 'spec', struct('f', fr * 365.25, 'S', S, 'sigma2_bin', sb, 'R', R));
out.n_skip = ns1 + ns2;
end

function [R, S, sb] = misfit_ratio(gam, ct, fit, kk, Lf, fr, inb)
% misfit spectrum S of the lag series gam - ct (lags 1..Tmax) and its ratio R to
% the variance of the fit's power law + white in one frequency bin (band inb only)
r = gam(kk) - ct(kk);  r = r - mean(r);
S = 2 * abs(fft(r, Lf)) / numel(r);  S = S(1:Lf/2 + 1);
sb = nan(size(fr));  sb(inb) = sigma2_bin(fit, fr(inb));
R = S ./ sb;
end

function ip = local_peaks(R, inb, thr)
% interior local maxima of R in the band with R >= thr
ip = inb(2:end-1);  ip = ip(R(ip) > R(ip - 1) & R(ip) >= R(ip + 1) & R(ip) >= thr);
end

function C = proj_cos(P, f, N)
% projected cosine kernels at frequencies f (cycles/day)
C = pair_projavg(P, cos(2 * pi * (0:N-1)' * reshape(f, 1, [])));
end

function [F, C, rf, isx] = prune_added(F, C, rf, isx, snrf, fitc, nb, qmin)
% remove terms with variance 0 (any term), then the added term (isx) with the lowest SNR
% below qmin, refitting after each removal, until all pass
while true
    q = snrf(rf, C, F);  q(~isx) = Inf;  q(rf.w(nb+1:end) <= 0) = -Inf;
    [qm, j] = min(q);
    if isempty(qm) || qm >= qmin, break, end
    F(j) = [];  C(:, j) = [];  isx(j) = [];  rf = fitc(F, C);
end
end

function [F, C, rf, nskip] = refine_freqs(F, C, idx, fitc, P, N, dsep, keep_min)
% coordinate descent over the terms idx (in that order): each frequency shifted by
% +-1/3, +-2/3, +-1 bin (1/N), keeping the shift that lowers the chi2 of the joint fit
% the most, against the chi2 with the frequencies refined so far (no shift if none does).
% A shift that lands within dsep of any other frequency in F is skipped (counted in nskip);
% a shift whose projected kernel at lag 0 is < keep_min is skipped too (not counted).
F = F(:);  rf = fitc(F, C);  cur = rf.ssr;  nskip = 0;    % chi2 with the frequencies refined so far
for i = idx(:)'
    best = cur;  fb = F(i);  cb = C(:, i);  others = F([1:i-1, i+1:end]);
    for d = [-1 -2/3 -1/3 1/3 2/3 1] / N
        if any(abs(F(i) + d - others) <= dsep), nskip = nskip + 1;  continue, end
        Ct = C;  Ct(:, i) = proj_cos(P, F(i) + d, N);
        if Ct(1, i) < keep_min, continue, end
        ft = fitc(F, Ct);
        if ft.ssr < best, best = ft.ssr;  fb = F(i) + d;  cb = Ct(:, i); end
    end
    F(i) = fb;  C(:, i) = cb;  cur = best;
end
rf = fitc(F, C);
end

function v = sigma2_bin(fit, f)
% variance of the fit's power law + white (unprojected, covariance g at lags 0..N-1)
% in |freq - f| <= 1/(2N) and its mirror (circulant embedding of length 2N-2; f in cycles/day)
g = fit.g(:);  g(1) = g(1) + fit.nugget;
N = numel(g);  lam = real(fft([g; g(N-1:-1:2)]));  Lc = numel(lam);  d = 1 / (2 * N);
cs = [0; cumsum(lam)];                                     % cs(j+1) = sum of lam(1..j), lam(j) at (j-1)/Lc
win = @(a, b) cs(min(max(floor(b * Lc) + 1, 0), Lc) + 1) - cs(min(max(ceil(a * Lc), 0), Lc) + 1);
f = f(:);  v = zeros(size(f));
for i = 1:numel(f)
    v(i) = (win(f(i) - d, f(i) + d) + win(1 - f(i) - d, 1 - f(i) + d)) / Lc;
end
end
