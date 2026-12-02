function [t, N] = toy_epochs(gp, span)
%TOY_EPOCHS  Observed epochs of a daily series, in integer days from the first epoch.
%
%   [t, N] = toy_epochs(gp, span)
%
% INPUT
%   gp.type   'none'   every day 0..span-1 is observed
%             'random' synthetic gaps resembling a real GNSS series:
%                      gp.frac_single  fraction of isolated missing days
%                      gp.blocks       lengths (days) of missing blocks, placed at random
%                      gp.seed         seed of the pattern (fixed across realizations)
%             'json'   epochs of a real station (pgamit json):
%                      gp.file   e.g. 'arg.saja_ppp.json'
%                      gp.comp   component whose outlier flags are applied (1..3);
%                                flagged epochs are dropped, as for the empirical
%                                covariance of the real data. 0 = keep all epochs.
%                      gp.crop   keep the first gp.crop days (inf = whole series)
%   span      continuous length in days ('none' and 'random' only)
%
% OUTPUT
%   t   n x 1 observed days, t(1) = 0, t(end) = N - 1
%   N   continuous span in days (first to last observed epoch)

switch gp.type
    case 'none'
        t = (0:span-1)';

    case 'random'
        rs  = RandStream('mt19937ar', 'Seed', gp.seed);
        obs = true(span, 1);
        for b = gp.blocks(:)'
            s0 = randi(rs, [2, span - b]);
            obs(s0:s0+b-1) = false;
        end
        ns = round(gp.frac_single * span);
        obs(randperm(rs, span - 2, ns) + 1) = false;
        obs([1 end]) = true;               % keep the span fixed
        t = find(obs) - 1;

    case 'json'
        d  = jsondecode(fileread(gp.file));
        tm = d.observations.time_vector_mjd(:);
        if gp.comp > 0
            tm = tm(logical(d.raw_results(gp.comp).outlier_flags(:)));
        end
        if any(abs(tm - round(tm)) > 1e-6)
            error('toy_epochs: epochs are not on integer days; bin them first.')
        end
        t = round(tm - tm(1));
        t = t(t < gp.crop);

    otherwise
        error('toy_epochs: unknown gap type %s', gp.type)
end

N = t(end) + 1;
end
