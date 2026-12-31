function gam = pair_cross_empcov(X, vN, vE)
%PAIR_CROSS_EMPCOV  Empirical cross-covariance of two components at signed lags (prototype).
%
%   gam = pair_cross_empcov(X, vN, vE)
%
%   gam(tau + Tmax + 1) = (1/N_tau) * sum over pairs t_l - t_i = tau of vN_i * vE_l,
%   tau = -Tmax..Tmax, i epochs of the first component, l of the second (X from
%   pair_cross_setup). No mean removal. Lags without pairs are NaN.

L = X.L;  Tmax = X.Tmax;
a = zeros(X.Nc, 1);  a(X.posN) = vN;  e = zeros(X.Nc, 1);  e(X.posE) = vE;
if isfield(X, 'pwN'), a(X.posN(~X.pwN)) = 0;  e(X.posE(~X.pwE)) = 0; end   % only the epochs that enter the pairs
s = real(ifft(conj(fft(a, L)) .* fft(e, L)));
gam = [s(L-Tmax+1:L); s(1:Tmax+1)] ./ X.Ncr;
gam(X.Ncr == 0) = NaN;
end
