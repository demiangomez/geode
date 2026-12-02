function lg = geo_lags(k, Tmax)
%GEO_LAGS  Geometric lag set for the covariance fit.
%
%   lg = geo_lags(k, Tmax)
%
% Every lag 0..k, then steps of tau/k (ratio 1 + 1/k) up to Tmax (included).
% At lag tau the local Nyquist period is 2*tau/k, so a periodic component
% with period P is sampled without aliasing out to lag k*P/2, i.e. over its
% first k/2 cycles (at least 4 points per cycle over its first k/4 cycles).
% Number of lags ~ k + k*ln(Tmax/k).

lg = 0:min(k, Tmax);
while lg(end) < Tmax
    nxt = max(lg(end) + 1, round(lg(end) * (1 + 1 / k)));
    lg(end + 1) = min(nxt, Tmax); %#ok<AGROW>
end
end
