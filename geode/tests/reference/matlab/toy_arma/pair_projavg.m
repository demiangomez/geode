function gt = pair_projavg(P, b)
%PAIR_PROJAVG  Pair average of M0*R*M0' for stationary covariance functions b.
%
%   gt = pair_projavg(P, b)
%
% INPUT
%   P   output of pair_setup (epochs, A, K0)
%   b   N x Q covariance functions at lags 0..N-1 (one per column), where
%       R_il = b(|t_i - t_l|) on the observed epochs. b = [1; 0; ...] gives
%       the white-noise column h(tau) of M0*M0'.
%
% OUTPUT
%   gt  (Tmax+1) x Q: gt(tau+1, q) = (1/N_tau) * sum over observed pairs at
%       lag tau of [M0*R_q*M0']_il, with M0 = I - A*K0. This is the expected
%       empirical covariance of the step-1 residuals when the noise
%       covariance is R_q.
%
% M0*R*M0' = R - A*B - (A*B)' + A*G*A', with B = K0*R and G = B*K0'.
% B is a convolution of the rows of K0 with b; the lag sums of A*B, (A*B)'
% and A*G*A' are correlations on the daily grid (missing days are zero).

N  = P.N;
L  = P.L;
T1 = P.Tmax + 1;
Q  = size(b, 2);
gt = nan(T1, Q);

for q = 1:Q
    bc = zeros(L, 1);                      % symmetric kernel b(|lag|) on the circle
    bc(1:N) = b(1:N, q);
    bc(L-N+2:L) = b(N:-1:2, q);
    Fb = real(fft(bc));

    Bf = real(ifft(P.FK .* Fb));           % column k: (K0*R)(k,:) on the daily grid
    Bm = Bf(1:N, :) .* P.w;                % only observed epochs enter the pairs
    FB = fft(Bm, L);

    s23 = real(ifft(sum(conj(P.FA) .* FB + conj(FB) .* P.FA, 2)));   % A*B + (A*B)'
    G   = Bf(1:N, :)' * P.Kf;                                        % K0*R*K0' over all epochs of the step-1 fit
    s   = b(1:T1, q) .* P.Ntau - s23(1:T1) + P.Xi * G(:);
    gt(:, q) = s ./ P.Ntau;
end
gt(P.Ntau == 0, :) = NaN;
end
