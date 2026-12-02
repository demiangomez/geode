function gam = pair_empcov(P, v)
%PAIR_EMPCOV  Empirical covariance of a gapped series over the observed pairs.
%
%   gam = pair_empcov(P, v)
%
%   gam(tau+1) = (1/N_tau) * sum over observed pairs t_l - t_i = tau of v_i*v_l,
%   tau = 0..P.Tmax. No mean removal. Same estimator as
%   compute_empirical_covariance.m. Lags without pairs are NaN.

vf = zeros(P.N, 1);
vf(P.pos) = v;
if isfield(P, 'pw'), vf(P.pos(~P.pw)) = 0; end     % only the epochs that enter the pairs
s = real(ifft(abs(fft(vf, P.L)).^2));
gam = s(1:P.Tmax+1) ./ P.Ntau;
gam(P.Ntau == 0) = NaN;
end
