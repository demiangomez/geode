function B = kernel_spectra(n, alphas)
%KERNEL_SPECTRA  Spectral weights of the white kernel and of the power-law kernels DCorrFn_PLN(n, alpha).
%
%   B = kernel_spectra(n, alphas)      (n+1) x (1 + numel(alphas)): column 1 white, then power laws
%
% On the frequencies f_k = k/(2n), k = 0..n: kernel(tau) = sum_k B(k+1, j) cos(2 pi f_k tau) exactly
% for integer |tau| < n, with B >= 0. DCorrFn_PLN is the real part of ifft([f^-a, fliplr(f^-a)])
% normalized at lag 0, i.e. sum_k a_k cos(pi k tau / n), k = 0..2n-1, a_k >= 0, sum a_k = 1; bins k
% and 2n-k fold onto the same cosine. The white kernel is (1/2n) sum_k cos(pi k tau / n).
% Used for the spectral validity condition of the cross-covariance fit (fit_cross_spec) and for
% the colored kernel of model (b) (kernel_from_spectrum).
c = 0.85;  f = (c * (1:n) / n + (1 - c) * (0:n-1) / n) / 2;
B = zeros(n + 1, 1 + numel(alphas));
a = ones(1, 2 * n) / (2 * n);  B(:, 1) = fold(a, n);
for j = 1:numel(alphas)
    l = 1 ./ f.^alphas(j);  PS = [l, fliplr(l)];  B(:, j + 1) = fold(PS / sum(PS), n);
end
end

function b = fold(a, n)
b = zeros(n + 1, 1);  b(1) = a(1);  b(n + 1) = a(n + 1);
b(2:n) = a(2:n) + a(2 * n:-1:n + 2);
end
