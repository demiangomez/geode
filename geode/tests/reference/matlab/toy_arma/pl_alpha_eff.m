function ae = pl_alpha_eff(w, alphas, nugget, N, share)
%PL_ALPHA_EFF  Effective spectral index of the fitted power-law noise.
%
%   ae = pl_alpha_eff(w, alphas, nugget, N)
%   ae = pl_alpha_eff(w, alphas, nugget, N, share)
%
% Each power-law kernel DCorrFn_PLN(N, alpha_j) is built from its spectrum, so
% the fitted power-law noise has the exact two-sided spectrum (cycles/day)
%   Phi_c(f) = sum_j w_j f^-alpha_j / nu_j,  nu_j = mean of f_m^-alpha_j over the
%   DCorrFn_PLN grid f_m = (m - 0.15) / (2N), m = 1..N,
% and white noise has the flat spectrum nugget.
% The floor is the shallowest power law (the alpha = 0.5 component) plus white
% noise; the steep part is the other power laws. The band runs from
% f_L = 1/N to f_U, where the floor takes the fraction 'share' of the power
% (default 0.1): steep(f_U) = (1/share - 1) * floor(f_U); f_U = Nyquist if the
% floor never reaches it. The effective index is the chord slope of Phi_c
% (all power laws) over the band, which equals the average of the local index
%   alpha_loc(f) = -d ln Phi_c / d ln f
% over ln f:
%   alpha_bar = [ln Phi_c(f_L) - ln Phi_c(f_U)] / ln(f_U / f_L).
% If the floor already exceeds the share at f_L (empty band), alpha_bar is the
% local index at f_L (the limit of the chord as f_U -> f_L), and band_empty is set.
%
% INPUT
%   w       power-law variances, one per alpha (mm^2)
%   alphas  spectral indices of the basis
%   nugget  white-noise variance (mm^2)
%   N       span in days (the length passed to DCorrFn_PLN)
%   share   floor share of the power at the upper edge (default 0.1)
%
% OUTPUT fields: alpha (effective index), fL, fU (band edges, cycles/yr),
%   loc_fL, loc_fU (local index at the edges), band_empty, at_nyquist

if nargin < 5 || isempty(share), share = 0.1; end
w = w(:)';  alphas = alphas(:)';
ae = struct('alpha', NaN, 'fL', 365.25 / N, 'fU', NaN, 'loc_fL', NaN, 'loc_fU', NaN, ...
            'band_empty', false, 'at_nyquist', false);
if ~any(w > 0), return, end
fg = (0.85 * (1:N) / N + 0.15 * (0:N-1) / N) / 2;              % DCorrFn_PLN grid, cycles/day
nu = arrayfun(@(a) mean(fg.^-a), alphas);
amp = w ./ nu;                                                  % spectral amplitudes
[~, i0] = min(alphas);  st = true(size(alphas));  st(i0) = false;
Pc  = @(f) sum(amp .* f.^-alphas);                              % all power laws
Pst = @(f) sum(amp(st) .* f.^-alphas(st));                      % steep part
Pfl = @(f) amp(i0) * f^-alphas(i0) + nugget;                    % floor
loc = @(f) sum(alphas .* amp .* f.^-alphas) / Pc(f);
fL = 1 / N;  fN = 0.5;  r = 1 / share - 1;
h  = @(x) log(Pst(exp(x))) - log(r * Pfl(exp(x)));            % decreasing in x
ae.loc_fL = loc(fL);
if Pst(fL) <= r * Pfl(fL)                                       % empty band
    ae.band_empty = true;  ae.alpha = ae.loc_fL;  ae.fU = ae.fL;  ae.loc_fU = ae.loc_fL;
    return
end
if h(log(fN)) >= 0
    fU = fN;  ae.at_nyquist = true;
else
    fU = exp(fzero(h, log([fL fN])));
end
ae.fU = fU * 365.25;  ae.loc_fU = loc(fU);
ae.alpha = (log(Pc(fL)) - log(Pc(fU))) / (log(fU) - log(fL));
end
