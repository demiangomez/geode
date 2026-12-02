function P = pair_setup(t, A, K0, Tmax, opt)
%PAIR_SETUP  Precompute the lag-pair structure of a gapped daily series and the
% ETM projection pieces used by pair_empcov and pair_projavg.
%
%   P = pair_setup(t, A, K0, Tmax)
%   P = pair_setup(t, A, K0, Tmax, opt)
%
% INPUT
%   t     n x 1 observed epochs, integer days (gaps allowed, increasing)
%   A     n x u ETM design matrix on the observed epochs
%   K0    u x n step-1 estimator, x0 = K0*y, K0 = (A'*P0*A + Nc) \ (A'*P0)
%   Tmax  largest lag (days) returned by the pair averages
%   opt   optional struct: .t0 grid origin (default t(1)); .N grid length (default last
%         epoch + 1); .pw logical n x 1, the epochs that enter the pairs (default all).
%         With .pw, the step-1 fit (A, K0) still uses all n epochs, but the empirical
%         covariance and the pair averages use only the epochs with pw true, e.g. the
%         epochs common to all components.
%
% The pair average of an n x n matrix X at lag tau is
%   (1/N_tau) * sum of X(i,l) over observed pairs with t_l - t_i = tau,
% i.e. exactly what the empirical covariance estimator averages. All
% quantities are laid out on the continuous daily grid (length N = span)
% with zeros on the missing days, so lag sums become FFT correlations:
% O(u N log N) per covariance function instead of O(n^2 u) with matrices.

if nargin < 5, opt = struct(); end
t0 = t(1);  if isfield(opt, 't0'), t0 = opt.t0; end
t = t(:) - t0;
if any(abs(t - round(t)) > 1e-9)
    error('pair_setup: epochs must be integer days')
end
t   = round(t);
pos = t + 1;
N   = pos(end);  if isfield(opt, 'N'), N = max(N, opt.N); end
n   = numel(t);
pw  = true(n, 1);  if isfield(opt, 'pw'), pw = logical(opt.pw(:)); end
u   = size(A, 2);
L   = 2^nextpow2(2 * N);          % >= 2N - 1: no circular wrap at any lag

w = zeros(N, 1);
w(pos(pw)) = 1;                   % epochs that enter the pairs
Fw   = fft(w, L);
Ntau = round(real(ifft(abs(Fw).^2)));
Ntau = Ntau(1:Tmax+1);            % number of observed pairs per lag

Af = zeros(N, u);  Af(pos(pw), :) = A(pw, :);
Kf = zeros(N, u);  Kf(pos, :) = K0';
FA = fft(Af, L);
FK = fft(Kf, L);

% Xi(tau, (m-1)*u + k) = sum_i A(i,k) A(i+tau,m): pair sums of A*G*A' for any G
Xi = zeros(Tmax + 1, u * u);
for m = 1:u
    for k = 1:u
        x = real(ifft(conj(FA(:, k)) .* FA(:, m)));
        Xi(:, (m - 1) * u + k) = x(1:Tmax+1);
    end
end

P = struct('t', t, 'pos', pos, 'N', N, 'n', n, 'u', u, 'L', L, 'Tmax', Tmax, ...
           'w', w, 'Ntau', Ntau, 'FA', FA, 'FK', FK, 'Kf', Kf, 'Xi', Xi, ...
           'A', A, 'K0', K0, 'pw', pw);
end
