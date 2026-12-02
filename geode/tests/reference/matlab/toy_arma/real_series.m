function [t, A, y, p0, info] = real_series(name, keep_log, common)
%REAL_SERIES  Real test series of the detection work, with their ETM design matrix.
%
%   [t, A, y, p0, info] = real_series(name)          name: 'saja N' | 'saja E' | 'saja U' | 'NAUS U' |
%                                                          'igm1 N' | 'igm1 E' | 'igm1 U' |
%                                                          'alum N' | 'alum E' | 'alum U'
%   [t, A, y, p0, info] = real_series(name, true)    keep the postseismic log term (saja, NAUS)
%   [t, A, y, p0, info] = real_series(name, keep_log, true)   common epochs: an epoch flagged as
%                                                    an outlier in any component is dropped from all
%                                                    (json files only; t = 0 is then the same day for all)
%
% t   epochs, days from the first observation
% A   ETM design matrix (offset, rate, annual and semiannual sin/cos, plus jumps)
% y   observations [mm]
% p0  step-1 weights (1 / obs_sigma^2 for the GeoDE json files, equal for NAUS)
% saja and NAUS: by default the postseismic log term is removed (column 7 in both
% files): saja, Maule 2010, log10(1 + dt/0.5 yr); NAUS, the 2001 relaxation. Both are
% predicted by the earthquake model, not visible in the data. igm1 (arg.igm1_igs20.json,
% 2003-2026): the ETM is used as it is (co- and postseismic terms of Maule 2010 and
% Illapel 2015, a mechanical jump), since the series has interseismic data before them.
% alum (arg.alum_ppp.json, 2008-2026): the file has no design matrix, so A is rebuilt
% from its function list with GeoDE's conventions (checked against obs - residuals to
% 0.01 mm): rate in years from t_ref, sin/cos(2 pi k fyear), jumps and
% log10(1 + dt/T) from the event time (epochs at 12:00), dt in years; ETM kept as it is
% (co- and postseismic terms of Maule 2010 and Illapel 2015 with T = 0.05 and 1 yr, two
% antenna changes in 2025).
% Outlier flags stay as in the original fits. info: struct with the name, whether the log
% column was removed and the kept column count; for alum also the column names, the
% epochs in MJD (12:00) and the event times in MJD.

if nargin < 2 || isempty(keep_log), keep_log = false; end
if nargin < 3, common = false; end
here = fileparts(fileparts(mfilename('fullpath')));
switch name
    case {'saja N', 'saja E', 'saja U', 'igm1 N', 'igm1 E', 'igm1 U'}
        comp = find('NEU' == name(end));
        files = struct('saja', 'arg.saja_ppp.json', 'igm1', 'arg.igm1_igs20.json');
        d = jsondecode(fileread(fullfile(here, files.(name(1:4)))));
        r = d.raw_results(comp);  keep = logical(r.outlier_flags(:));
        if common, keep = all([d.raw_results.outlier_flags], 2); end
        tm = d.observations.time_vector_mjd(keep);
        t = round(tm - tm(1));  A = d.design_matrix(keep, :);  y = 1e3 * d.observations.neu(comp, keep)';
        p0 = 1 ./ (1e3 * r.obs_sigmas(keep)).^2;
    case {'alum N', 'alum E', 'alum U'}
        comp = find('NEU' == name(end));
        d = jsondecode(fileread(fullfile(here, 'arg.alum_ppp.json')));
        r = d.raw_results(comp);  keep = logical(r.outlier_flags(:));
        if common, keep = all([d.raw_results.outlier_flags], 2); end
        tm = d.observations.time_vector_mjd(keep);
        t = round(tm - tm(1));  y = 1e3 * d.observations.neu(comp, keep)';  p0 = 1 ./ (1e3 * r.obs_sigmas(keep)).^2;
        [A, names, tev] = etm_from_functions(d.functions, tm(:) + 0.5, d.observations.time_vector(keep));
    case 'NAUS U'
        S = load(fullfile(here, 'toy_arma', 'results_real', 'naus_U_analysis.mat'));
        t = round(S.mjd - S.mjd(1));  A = S.A;  y = S.y;  p0 = ones(numel(y), 1);
    otherwise
        error('real_series: unknown series %s', name);
end
ilog = 7;
if startsWith(name, 'igm1') || startsWith(name, 'alum'), keep_log = true; end     % ETM kept as it is
info = struct('name', name, 'log_removed', ~keep_log, 'log_column', ilog, 'ncol', size(A, 2) - ~keep_log);
if startsWith(name, 'alum'), info.names = names;  info.mjd = tm(:) + 0.5;  info.tev = tev; end
if ~keep_log
    c = A(:, ilog);
    assert(all(diff(c) >= 0) && numel(unique(round(c, 6))) > 2, 'real_series: column %d is not the log term', ilog);
    A(:, ilog) = [];
end
end

function [A, names, tev] = etm_from_functions(F, mjd, fy)
% GeoDE ETM columns from the json function list (polynomial, periodic, jumps with logs)
if ~iscell(F), F = num2cell(F); end
fy = fy(:);  A = [];  names = {};  tev = [];
for k = 1:numel(F)
    f = F{k};
    switch f.object
        case 'polynomial'
            for p = 0:size(f.params, 2) - 1, A = [A, (fy - f.t_ref).^p]; names{end+1} = sprintf('poly%d', p); end %#ok<AGROW>
        case 'periodic'
            nf = numel(f.frequencies);
            for j = 1:nf, A = [A, sin(2 * pi * j * fy)]; names{end+1} = sprintf('sin%d', j); end %#ok<AGROW>
            for j = 1:nf, A = [A, cos(2 * pi * j * fy)]; names{end+1} = sprintf('cos%d', j); end %#ok<AGROW>
        case 'jump'
            jd = f.jump_date;  te = jd.mjd + (jd.hour * 3600 + jd.minute * 60 + jd.second) / 86400;  tev(end+1) = te; %#ok<AGROW>
            H = double(mjd >= te);  tag = sprintf('%d.%03d', jd.year, jd.doy);
            A = [A, H];  names{end+1} = ['jump ' tag]; %#ok<AGROW>
            for T = f.relaxation(:)'
                A = [A, H .* log10(1 + max(mjd - te, 0) / 365.25 / T)];  names{end+1} = sprintf('log %s T=%g', tag, T); %#ok<AGROW>
            end
    end
end
end
