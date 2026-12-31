function out = toy_gls(y, A, Lix, gs, nug, irate, vce)
%TOY_GLS  GLS refit of the ETM with a fitted noise covariance, plus collocation split.
%
%   out = toy_gls(y, A, Lix, gs, nug, irate)
%
% INPUT
%   y      n x 1 observations
%   A      n x u ETM design matrix
%   Lix    n x n lag index |t_i - t_l| + 1 on the observed epochs (gaps allowed)
%   gs     N x 1 colored-noise covariance at lags 0..N-1
%   nug    white-noise variance
%   irate  rate column of A
%
% C = gs(|t_i - t_l|) + nug*I on the observed epochs. If C is not positive
% definite, increasing diagonal jitter is added until chol succeeds and
% out.jitter records it (0 = none).
%
% OUTPUT fields: x, rate, srate (formal sigma from (A'C^-1A)^-1), Qx (that matrix), s_hat
%   (collocation signal Cs*C^-1*v), n_hat = v - s_hat, jitter, ok
%
% vce = true (optional): variance factors (unit-weight variances) of the two
% components of C, colored Cs and white nug*I, as in variance component
% estimation: f_k = v'W C_k W v / tr(W C_k W Qv), W = C^-1, Qv = C - A N^-1 A',
% N = A'WA; E[f_k] = 1 if C is right. out.vf = [f_colored, f_white, s0^2]
% (s0^2 = v'Wv/(n-u)), out.red = [r_colored, r_white] (their redundancies,
% summing to n - u). Costs one triangular inversion (for tr(W)).

n  = numel(y);
Cs = gs(Lix);
C  = Cs;
C(1:n+1:end) = C(1:n+1:end) + nug;

out = struct('x', [], 'rate', NaN, 'srate', NaN, 's_hat', [], 'n_hat', [], ...
             'jitter', 0, 'ok', false);
[Lc, flag] = chol(C, 'lower');
if flag
    d0  = mean(diag(C));
    jit = 1e-8 * d0;
    while flag && jit < d0
        [Lc, flag] = chol(C + jit * eye(n), 'lower');
        out.jitter = jit;
        jit = 10 * jit;
    end
    if flag, return, end
end

Aw = Lc \ A;
yw = Lc \ y;
[Q, R] = qr(Aw, 0);
x  = R \ (Q' * yw);
Ri = inv(R);
Qx = Ri * Ri';

v = y - A * x;
s_hat = Cs * (Lc' \ (Lc \ v));

out.x      = x;
out.rate   = x(irate);
out.srate  = sqrt(Qx(irate, irate));
out.Qx     = Qx;
out.s_hat  = s_hat;
out.n_hat  = v - s_hat;
out.ok     = true;
if nargin > 6 && vce
    u   = size(A, 2);
    Wv  = Lc' \ (Lc \ v);
    WA  = Lc' \ Aw;
    Li  = Lc \ eye(n);  trW = sum(Li(:).^2);  clear Li
    r_w = nug * (trW - trace(Qx * (WA' * WA)));          % tr(W Cw W Qv), Cw = nug*I
    r_c = (n - u) - r_w;
    q   = v' * Wv;  q_w = nug * (Wv' * Wv);  q_c = q - q_w;
    out.vf  = [q_c / r_c, q_w / r_w, q / (n - u)];
    out.red = [r_c, r_w];
end
end
