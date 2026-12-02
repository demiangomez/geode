function [Sig, Ntau] = ecov_sigma(P, lags, ct)
%ECOV_SIGMA  Covariance of the empirical covariance in one pass (= ecov_eval(ecov_setup(P, lags), ct)).
%
%   [Sig, Ntau] = ecov_sigma(P, lags, ct)
%
% INPUT
%   P     pair_setup output (observed epochs on the daily grid)
%   lags  K lags (days) at which the empirical covariance is fitted
%   ct    N x 1 covariance of the series at lags 0..N-1, treated as stationary
%         (NaN entries are taken as 0)
%
% Same formula as ecov_setup + ecov_eval:
%   Cov(gam(tau1), gam(tau2)) = 1/(N1*N2) * sum_d R12(d) *
%        [ct(d) ct(d + tau2 - tau1) + ct(d + tau2) ct(d - tau1)]
% with R12(d) = sum_i p1(i) p2(i+d) the pair-overlap counts (p_tau(i) = w(i) w(i+tau)).
% For one evaluation per gap pattern this is faster and needs no storage:
%   - each R12 is used right after its inverse FFT, instead of being stored for all
%     pairs (K(K+1)/2 x (2N-1), 0.1-0.4 GB) and read back with strided access;
%   - the FFT length is the smallest 2^a, 3*2^a or 5*2^a >= 2N - 1 (no wrap-around, so
%     the counts are exact), instead of the next power of 2 >= 2N;
%   - the inverse FFT uses the conjugate symmetry of a real correlation;
%   - the sum over d runs only where R12 can be nonzero, -(N-1-tau1) <= d <= N-1-tau2,
%     with contiguous slices of ct.
% The counts are rounded to integers as in ecov_setup, so the result agrees with
% ecov_eval(ecov_setup(P, lags), ct) to rounding of the sums (relative 1e-14).
% ecov_setup + ecov_eval remain the choice when several model covariances are
% evaluated for the same gap pattern.

lags = lags(:);  K = numel(lags);  N = P.N;
L = smooth_len(2 * N - 1);
Fp = zeros(L, K);  Ntau = zeros(K, 1);
for a = 1:K
    tau = lags(a);
    p = zeros(N, 1);
    p(1:N-tau) = P.w(1:N-tau) .* P.w(1+tau:N);
    Ntau(a) = sum(p);
    Fp(:, a) = fft(p, L);
end
ct = ct(:);  ct(~isfinite(ct)) = 0;
cp = zeros(4 * N, 1);                         % lag l stored at index l + 2N
cp(2*N - (N-1):2*N + (N-1)) = [flipud(ct(2:N)); ct(1:N)];
o = 2 * N;                                    % index of lag 0 in cp
Sig = zeros(K);
for a = 1:K
    t1 = lags(a);  Fa = conj(Fp(:, a));
    for b = a:K
        t2 = lags(b);
        r  = ifft(Fa .* Fp(:, b), 'symmetric');           % R12(d) at d mod L
        d1 = -(N - 1 - t1);  d2 = N - 1 - t2;             % R12 = 0 outside [d1, d2]
        if d2 < d1, continue, end
        if d1 < 0
            R = round([r(L + d1 + 1:L); r(1:d2 + 1)]);    % d = d1..-1, then 0..d2
        else
            R = round(r(d1 + 1:d2 + 1));
        end
        f = cp(o + d1:o + d2) .* cp(o + d1 + t2 - t1:o + d2 + t2 - t1) + ...
            cp(o + d1 + t2:o + d2 + t2) .* cp(o + d1 - t1:o + d2 - t1);
        v = (R' * f) / (Ntau(a) * Ntau(b));
        Sig(a, b) = v;  Sig(b, a) = v;
    end
end
end

function L = smooth_len(n)
% smallest length >= n of the form 2^a, 3*2^a or 5*2^a (fast FFT sizes; lengths with
% larger odd factors, e.g. 3^5*7^2, are up to 3x slower)
L = min([1 3 5] .* 2.^ceil(log2(n ./ [1 3 5])));
end
