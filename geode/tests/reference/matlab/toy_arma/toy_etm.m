function [A, names, irate, x_true] = toy_etm(t, etm)
%TOY_ETM  Trajectory-model design matrix on the observed epochs.
%
%   [A, names, irate, x_true] = toy_etm(t, etm)
%
% INPUT
%   t             n x 1 observed epochs, days from the first epoch (gaps allowed)
%   etm.seasonal  true -> annual and semiannual sin/cos
%   etm.jumps     days of the step functions (Heaviside at t >= jump)
%   etm.relax     k x 2 [t_eq tau] in days: log(1 + (t - t_eq)/tau) for t >= t_eq.
%                 t_eq < 0 is an event before the series (as in arg.saja_ppp.json),
%                 whose relaxation spans the whole record.
%   etm.rate      true rate [mm/yr]
%
% OUTPUT
%   A       n x u design matrix (rate column in mm/yr, time in years)
%   names   1 x u column labels
%   irate   index of the rate column
%   x_true  u x 1 true parameters (only the rate matters: residuals and
%           estimation errors do not depend on x_true)

n  = numel(t);
ty = t(:) / 365.25;

A      = [ones(n, 1), ty];
names  = {'offset', 'rate'};
x_true = [0; etm.rate];
irate  = 2;

if etm.seasonal
    A      = [A, sin(2*pi*ty), cos(2*pi*ty), sin(4*pi*ty), cos(4*pi*ty)];
    names  = [names, {'sin1', 'cos1', 'sin2', 'cos2'}];
    x_true = [x_true; 1.5; -1.0; 0.5; 0.3];
end

for tj = etm.jumps(:)'
    A      = [A, double(t(:) >= tj)];
    names  = [names, {sprintf('jump@%d', tj)}];
    x_true = [x_true; 8];
end

for r = 1:size(etm.relax, 1)
    dt  = t(:) - etm.relax(r, 1);
    col = zeros(n, 1);
    col(dt >= 0) = log1p(dt(dt >= 0) / etm.relax(r, 2));
    A      = [A, col];
    names  = [names, {sprintf('log@%d/%d', etm.relax(r, 1), etm.relax(r, 2))}];
    x_true = [x_true; 6];
end
end
