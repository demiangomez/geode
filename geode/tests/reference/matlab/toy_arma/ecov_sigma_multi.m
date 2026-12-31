function [SigA, SigX, slags] = ecov_sigma_multi(P, lags, CT, prs)
%ECOV_SIGMA_MULTI  Sigma of several components and of their cross-covariances on common
% epochs, from one set of overlap counts (prototype).
%
%   [SigA, SigX, slags] = ecov_sigma_multi(P, lags, CT, prs)
%
% INPUT
%   P     pair_setup output for the epochs common to all components (only P.w, P.N used)
%   lags  K fitted lags (days, increasing, lags(1) = 0)
%   CT    covariances of the M components at lags 0..N-1 (N x M, treated as stationary,
%         NaN taken as 0), e.g. the projected step-1 fits
%   prs   np x 2 pairs of components (columns of CT) for the cross Sigma
%
% OUTPUT
%   SigA   K x K x M: Sigma of each component, = ecov_sigma(P, lags, CT(:, m))
%   SigX   (2K-1) x (2K-1) x np: Sigma of the empirical cross-covariance of each pair at
%          the signed lags slags, first pass with no cross-correlation,
%          = ecov_sigma_cross on the common epochs
%   slags  signed lags [-lags(K:-1:2), lags]
%
% With the same epochs in every component, p_tau(i) = w(i) w(i+tau) and
% p_{-tau}(i) = p_tau(i - tau), so the overlap counts of signed lags are shifts of those of
% the unsigned lags: Z_{sA ta, sB tb}(d) = Z_ab(d + dA - dB), dA = ta if sA < 0, else 0.
% Each inverse FFT for a pair of fitted lags (K(K+1)/2 of them) therefore serves the M auto
% Sigmas and the 4 sign combinations of every cross Sigma; only the dot products remain.

lags = lags(:);  K = numel(lags);  N = P.N;  M = size(CT, 2);  np = size(prs, 1);
L = min([1 3 5] .* 2.^ceil(log2((2 * N - 1) ./ [1 3 5])));
Fp = zeros(L, K);  Ntau = zeros(K, 1);
for a = 1:K
    tau = lags(a);  p = zeros(N, 1);  p(1:N-tau) = P.w(1:N-tau) .* P.w(1+tau:N);
    Ntau(a) = sum(p);  Fp(:, a) = fft(p, L);
end
o = 2 * N + 1;  cp = zeros(4 * N + 1, M);               % lag l of component m at cp(o + l, m)
CT(~isfinite(CT)) = 0;
for m = 1:M, cp(o - (N-1):o + (N-1), m) = [flipud(CT(2:N, m)); CT(1:N, m)]; end
slags = [-flipud(lags(2:end)); lags];  iz = K;          % index of lag 0 in slags
SigA = zeros(K, K, M);  SigX = zeros(2 * K - 1, 2 * K - 1, np);
for a = 1:K
    t1 = lags(a);  Fa = conj(Fp(:, a));
    for b = a:K
        t2 = lags(b);
        d1 = -(N - 1 - t1);  d2 = N - 1 - t2;
        if d2 < d1, continue, end
        r = ifft(Fa .* Fp(:, b), 'symmetric');
        if d1 < 0, R = round([r(L + d1 + 1:L); r(1:d2 + 1)]); else, R = round(r(d1 + 1:d2 + 1)); end
        R = R' / (Ntau(a) * Ntau(b));
        i1 = o + d1;  i2 = o + d2;                                 % contiguous slices, all components at once
        v = R * (cp(i1:i2, :) .* cp(i1 + t2 - t1:i2 + t2 - t1, :) + cp(i1 + t2:i2 + t2, :) .* cp(i1 - t1:i2 - t1, :));
        SigA(a, b, :) = v;  SigA(b, a, :) = v;
        if np == 0, continue, end
        sa = 1;  if t1 > 0, sa = [1 -1]; end
        sb = 1;  if t2 > 0, sb = [1 -1]; end
        for s1 = sa
            for s2 = sb
                dA = t1 * (s1 < 0);  dB = t2 * (s2 < 0);  sh = dB - dA;  dl = s2 * t2 - s1 * t1;
                iA = iz + s1 * (a - 1);  iB = iz + s2 * (b - 1);
                v = R * (cp(i1 + sh:i2 + sh, prs(:, 1)) .* cp(i1 + sh + dl:i2 + sh + dl, prs(:, 2)));
                SigX(iA, iB, :) = v;  SigX(iB, iA, :) = v;
            end
        end
    end
end
end
