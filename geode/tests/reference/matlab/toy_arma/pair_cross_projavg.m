function gt = pair_cross_projavg(X, b)
%PAIR_CROSS_PROJAVG  Pair average of M_N*R*M_E' for cross-covariance kernels (prototype).
%
%   gt = pair_cross_projavg(X, b)
%
% INPUT
%   X   pair_cross_setup output
%   b   (2*Nc-1) x Q kernels at signed lags -(Nc-1)..(Nc-1) (row tau + Nc), with
%       R_il = b(t_l - t_i), i an epoch of the first component, l of the second.
%       Even kernels (white, power laws, cosines) and odd ones (sines) are allowed.
%
% OUTPUT
%   gt  (2*Tmax+1) x Q: gt(tau + Tmax + 1, q) = (1/N_tau) * sum over pairs with
%       t_l - t_i = tau of [M_N*R_q*M_E']_il, M = I - A*K0 of each component: the
%       expected empirical cross-covariance of the step-1 residuals (Part 2 eq. 4 with
%       two operators).
%
% M_N*R*M_E' = R - A_N*B - D*A_E' + A_N*G*A_E', with B = K0_N*R, D = R*K0_E',
% G = K0_N*R*K0_E'. B and D are convolutions on the daily grid, and the lag sums of
% A_N*B and D*A_E' are correlations (missing days are zero).

Nc = X.Nc;  L = X.L;  Tmax = X.Tmax;  Q = size(b, 2);
sg = @(x) [x(L-Tmax+1:L); x(1:Tmax+1)];
gt = nan(2 * Tmax + 1, Q);
for q = 1:Q
    bc = zeros(L, 1);  bc(1:Nc) = b(Nc:2*Nc-1, q);  bc(L-Nc+2:L) = b(1:Nc-1, q);   % b(tau) at tau mod L
    Fb = fft(bc);
    Bf = real(ifft(X.FKN .* Fb));  Bf = Bf(1:Nc, :);  Bm = Bf .* X.wE;   % B(k, l): rows on the grid of the second component
    Dm = real(ifft(X.FKE .* conj(Fb)));  Dm = Dm(1:Nc, :) .* X.wN;   % D(i, m): rows on the grid of the first
    s2 = real(ifft(sum(conj(X.FAN) .* fft(Bm, L), 2)));
    s3 = real(ifft(sum(conj(fft(Dm, L)) .* X.FAE, 2)));
    G  = Bf' * X.KfE;                                           % over all epochs of the step-1 fits
    s  = b(Nc-Tmax:Nc+Tmax, q) .* X.Ncr - sg(s2) - sg(s3) + X.XiNE * G(:);
    gt(:, q) = s ./ X.Ncr;
end
gt(X.Ncr == 0, :) = NaN;
end
