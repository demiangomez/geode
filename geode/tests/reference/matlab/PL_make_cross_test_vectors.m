%% PL_make_cross_test_vectors.m
% Test vectors for the cross-component covariance method described in
% docs/geode_handoff/GeoDE_cross_covariance_spec.md.  For each station
% and each pair (N-E, N-U, E-U): the per-component auto-fit inputs, every
% intermediate of the cross-covariance pipeline, and the final parameter
% cross-covariance matrix.  Output: ../../data/noise_vectors/ (geode/tests/data/noise_vectors).
%
% Stations: igm1 (11 ETM columns, 3 pairs) and saja (6 columns, 3 pairs).
% Uses common epochs for the noise analysis (Section 9 of the cross-cov
% doc).  Both cross-covariance models are fitted:
%   1. constant-coherence (eq. 16-17): two scalar coherences h_w, h_c
%   2. power-law cross-spectrum (eq. 18-19): alpha_x grid search
%
% The single-component auto fits are saved per component as inputs; the
% cross intermediates are saved per pair.  Each .mat file is one pair.
% The auto test vectors (saja_n.mat etc.) already exist and are not
% regenerated here.

clc
clear
close all

here = fileparts(mfilename('fullpath'));
addpath(here, fullfile(here, 'toy_arma'));
outdir = fullfile(here, '..', '..', 'data', 'noise_vectors');
if ~exist(outdir, 'dir')
    mkdir(outdir);
end

stations = {'igm1', 'saja'};
files = struct('igm1', 'arg.igm1_igs20.json', ...
               'saja', 'arg.saja_ppp.json');

% basis spectral indices (eq. 6 of the cross-cov doc)
set_alphas = 0.5:0.25:1.5;
nb = numel(set_alphas);
set_white_min = 0.25;
set_k = 16;
NEU = 'NEU';
pairs = [1 2; 1 3; 2 3];
pair_labels = {'NE', 'NU', 'EU'};

% alpha-cross grid (Section 6.4)
set_agrid = 0.25:0.125:2.0;
na = numel(set_agrid);

opt = optimoptions('lsqlin', 'Display', 'off');

for is = 1:numel(stations)
    st = stations{is};
    tc_st = tic;
    fprintf('\n========== %s ==========\n', upper(st));

    %% load data, common-epoch mask (Section 9)
    d = jsondecode(fileread(fullfile(here, files.(st))));
    mjd = d.observations.time_vector_mjd(:);
    ko = [d.raw_results.outlier_flags];
    kc = all(ko, 2);
    clear d

    first = arrayfun(@(c) mjd(find(ko(:, c), 1)), 1:3);
    last = arrayfun(@(c) mjd(find(ko(:, c), 1, 'last')), 1:3);
    off = round(first - min(first));
    Nu = round(max(last) - min(first)) + 1;
    Tmax = floor(Nu / 2);
    T1 = Tmax + 1;

    % power-law kernels (eq. 7)
    Gb = zeros(Nu, nb);
    for j = 1:nb
        Gb(:, j) = DCorrFn_PLN(Nu, set_alphas(j))';
    end
    d0 = [1; zeros(Nu - 1, 1)];
    lg = geo_lags(set_k, Tmax);

    %% per-component: step-1 fit, auto noise fit, GLS (noise-model spec)
    CT = [];
    C = struct([]);
    for c = 1:3
        [t, A, y, p0, info] = real_series([st ' ' NEU(c)]);
        t = t + off(c);

        op = struct('t0', 0, 'N', Nu, 'pw', kc(ko(:, c)));
        K0 = (A' * (p0 .* A)) \ (A' .* p0');
        v0 = y - A * (K0 * y);

        P = pair_setup(t, A, K0, Tmax, op);
        Pf = pair_setup(t, A, K0, Nu - 1, op);

        Gtf = pair_projavg(Pf, Gb);
        htf = pair_projavg(Pf, d0);
        clear Pf

        gam = pair_empcov(P, v0);
        f0 = pl_fit(gam, Gtf(1:T1, :), htf(1:T1), Gb, lg, [], set_white_min);

        C(c).t = t;
        C(c).A = A;
        C(c).y = y;
        C(c).p0 = p0;
        C(c).P = P;
        C(c).v0 = v0;
        C(c).Gt = Gtf(1:T1, :);
        C(c).ht = htf(1:T1);
        C(c).gam = gam;
        C(c).info = info;

        CT = [CT, Gtf * f0.w + htf * f0.nugget]; %#ok<AGROW>
    end

    % Sigma weights (eq. 5): all auto + cross
    [SA, SX, sl] = ecov_sigma_multi(C(1).P, lg, CT, pairs);

    % full auto fit, GLS, and estimator K for each component
    for c = 1:3
        o = joint_harmonic_fit(C(c).gam, C(c).Gt, C(c).ht, ...
                               Gb, lg, SA(:, :, c), C(c).P, ...
                               struct('nugget_min', set_white_min));

        t = C(c).t;
        A = C(c).A;
        n = numel(t);

        gs = o.fit.g + o.Kc * o.fit.w(nb+1:end);
        Cm = gs(abs(t - t') + 1);
        Cm(1:n+1:end) = Cm(1:n+1:end) + o.fit.nugget;
        L = chol(Cm, 'lower');
        clear Cm

        Aw = L \ A;
        [~, R_] = qr(Aw, 0);
        Ri = inv(R_);
        C(c).Qx = Ri * Ri';
        C(c).K = C(c).Qx * (L' \ Aw)';
        clear L Aw

        C(c).w = o.fit.w;
        C(c).nug = o.fit.nugget;
        C(c).Psel = o.P_sel(:);

        ae_ = pl_alpha_eff(o.fit.w(1:nb), set_alphas, o.fit.nugget, Nu);
        C(c).alpha_eff = ae_.alpha;

        fprintf('  %s: white %.3f, PL %s, eff. alpha %.2f, rate sigma %.3f mm/yr\n', ...
                NEU(c), o.fit.nugget, sprintf('%.3f ', o.fit.w(1:nb)), ...
                C(c).alpha_eff, sqrt(C(c).Qx(2, 2)));
    end

    %% per pair: cross-covariance intermediates and fits
    for p = 1:3
        tc_pair = tic;
        ic1 = pairs(p, 1);
        ic2 = pairs(p, 2);
        a = C(ic1);
        e = C(ic2);

        % ---- metadata ----
        in_station = st;
        in_pair = pair_labels{p};
        in_comp1 = NEU(ic1);
        in_comp2 = NEU(ic2);

        % ---- per-component inputs ----
        comp1_t = a.t(:);
        comp1_v0 = a.v0(:);
        comp1_w = a.w(1:nb);
        comp1_nug = a.nug;
        comp1_Psel = a.Psel;
        comp1_wP = a.w(nb+1:end);
        comp1_K = a.K;
        comp1_Qx = a.Qx;
        comp1_alpha_eff = a.alpha_eff;

        comp2_t = e.t(:);
        comp2_v0 = e.v0(:);
        comp2_w = e.w(1:nb);
        comp2_nug = e.nug;
        comp2_Psel = e.Psel;
        comp2_wP = e.w(nb+1:end);
        comp2_K = e.K;
        comp2_Qx = e.Qx;
        comp2_alpha_eff = e.alpha_eff;

        % ---- cross setup (Section 3-4) ----
        X = pair_cross_setup(a.P, e.P, 0, 0, Tmax);
        cross_Nc = X.Nc;
        tau = (-(cross_Nc - 1):(cross_Nc - 1))';

        % signed-lag indices for C_NE (eq. 2)
        iNE = int32(e.t(:)' - a.t(:)) + cross_Nc;

        % empirical cross-covariance (eq. 3)
        cross_gam = pair_cross_empcov(X, a.v0, e.v0);

        % projected white kernel at signed lags
        Bw = double(tau == 0);
        Dw = pair_cross_projavg(X, Bw);

        % projected power-law kernels at signed lags (eq. 4)
        cross_Dfix = zeros(2 * Tmax + 1, 1 + nb);
        cross_Dfix(:, 1) = Dw;
        for j = 1:nb
            r_ = DCorrFn_PLN(cross_Nc, set_alphas(j))';
            Bcross_lag = r_(abs(tau) + 1);
            cross_Dfix(:, j + 1) = pair_cross_projavg(X, Bcross_lag);
        end

        % cross Sigma (eq. 5)
        cross_Sigma = SX(:, :, p);

        % signed fitted lags
        cross_fitted_lags = [-fliplr(lg(2:end)), lg];
        rows = cross_fitted_lags + Tmax + 1;

        %% periodic cross terms (periods within 2% in both components)
        Bper = zeros(numel(tau), 0);
        lper = [];
        Pc = [];
        for i = 1:numel(a.Psel)
            [dm, jm] = min(abs(e.Psel - a.Psel(i)) / a.Psel(i));
            if ~isempty(dm) && dm < 0.02
                Bper = [Bper, ...
                        cos(2 * pi * tau / a.Psel(i)), ...
                        sin(2 * pi * tau / a.Psel(i))]; %#ok<AGROW>
                lper = [lper, ...
                        sqrt(a.w(nb + i) * e.w(nb + jm)) * [1 1]]; %#ok<AGROW>
                Pc(end+1) = a.Psel(i); %#ok<AGROW>
            end
        end
        Dper = pair_cross_projavg(X, Bper);
        np_ = numel(lper);
        cross_periods_d = Pc(:);
        cross_lper = lper(:);

        %% Sigma whitening
        ok = isfinite(cross_gam(rows)) & all(isfinite(Dw(rows)), 2);
        Sx = cross_Sigma(ok, ok);
        jit = 1e-10 * mean(diag(Sx));
        [Lw, fl] = chol(Sx + jit * eye(sum(ok)), 'lower');
        while fl
            jit = 10 * jit;
            [Lw, fl] = chol(Sx + jit * eye(sum(ok)), 'lower');
        end

        gw = Lw \ cross_gam(rows(ok));
        Dw_w = Lw \ Dw(rows(ok));
        Dper_w = Lw \ Dper(rows(ok), :);

        %% constant-coherence model (eq. 16-17)
        Bsp_wc = kernel_spectra(cross_Nc, set_alphas);

        cosP_ = cos(pi * (0:cross_Nc-1)' * (0:cross_Nc) / cross_Nc);
        bh = cosP_ * sqrt((Bsp_wc(:, 2:end) * a.w(1:nb)) .* ...
                           (Bsp_wc(:, 2:end) * e.w(1:nb)));
        bh = [flipud(bh(2:end)); bh];
        Dh = pair_cross_projavg(X, bh);

        lb_w = sqrt(a.nug * e.nug);

        thB = lsqlin(Lw \ [Dw(rows(ok)), Dh(rows(ok)), Dper(rows(ok), :)], ...
                     Lw \ cross_gam(rows(ok)), [], [], [], [], ...
                     [-lb_w, -1, -lper]', [lb_w, 1, lper]', [], opt);

        cc_hw = thB(1) / lb_w;
        cc_hc = thB(2);
        cc_per = thB(3:end);

        % cross-covariance from constant-coherence
        cvB = double(tau == 0) * thB(1) + bh * thB(2);
        if np_ > 0
            cvB = cvB + Bper * thB(3:end);
        end
        cross_cov_cc = a.K * cvB(iNE) * e.K';
        cc_rate_corr = cross_cov_cc(2, 2) / sqrt(a.Qx(2, 2) * e.Qx(2, 2));

        %% power-law cross-spectrum model (eq. 18-19) with alpha-cross grid
        Bsp_wc_w = Bsp_wc(:, 1);
        SN = Bsp_wc * [a.nug; a.w(1:nb)];
        SE = Bsp_wc * [e.nug; e.w(1:nb)];
        sm = sqrt(SN .* SE);

        % pre-compute projected kernels for all trial alpha_cross
        Bsp_cross = zeros(cross_Nc + 1, na);
        Dcross = zeros(2 * Tmax + 1, na);
        for j = 1:na
            r_ = DCorrFn_PLN(cross_Nc, set_agrid(j))';
            Bcross_lag = r_(abs(tau) + 1);
            Dcross(:, j) = pair_cross_projavg(X, Bcross_lag);
            bb_ = kernel_spectra(cross_Nc, set_agrid(j));
            Bsp_cross(:, j) = bb_(:, 2);
        end

        % starter cutting planes
        kk0 = unique([1:21, round(logspace(log10(22), log10(cross_Nc + 1), 80))]);

        best_r = inf;
        best_j = 1;
        plx_rnorm = nan(1, na);
        best_th = [];

        for j = 1:na
            Djw = [Dw_w, Lw \ Dcross(rows(ok), j), Dper_w];
            lb_j = [-inf; -inf; -lper'];
            ub_j = [inf; inf; lper'];

            % cutting-plane iteration for |co_k| <= s(f_k) (eq. 13)
            kk = kk0;
            for it = 1:20
                Asp = [Bsp_wc_w(kk), Bsp_cross(kk, j); ...
                       -Bsp_wc_w(kk), -Bsp_cross(kk, j)];
                Ai = [Asp, zeros(size(Asp, 1), np_)];
                th = lsqlin(Djw, gw, Ai, [sm(kk); sm(kk)], ...
                            [], [], lb_j, ub_j, [], opt);
                viol = find(abs(Bsp_wc_w .* th(1) + Bsp_cross(:, j) .* th(2)) ...
                            > sm * (1 + 1e-9));
                if isempty(viol)
                    break
                end
                kk = union(kk, viol);
            end

            rn = norm(Djw * th - gw);
            plx_rnorm(j) = rn;
            if rn < best_r
                best_r = rn;
                best_j = j;
                best_th = th;
            end
        end

        plx_alpha = set_agrid(best_j);
        plx_theta_w = best_th(1);
        plx_wx = best_th(2);
        plx_per = best_th(3:end);

        % cross-covariance from power-law cross-spectrum
        rA_ = DCorrFn_PLN(cross_Nc, plx_alpha)';
        cvA = plx_theta_w * double(tau == 0) + plx_wx * rA_(abs(tau) + 1);
        if np_ > 0
            cvA = cvA + Bper * plx_per;
        end
        cross_cov_plx = a.K * cvA(iNE) * e.K';
        plx_rate_corr = cross_cov_plx(2, 2) / sqrt(a.Qx(2, 2) * e.Qx(2, 2));

        %% daily residual correlation (for reference)
        v1 = a.v0(a.P.pw);
        v2 = e.v0(e.P.pw);
        daily_resid_corr = corr(v1, v2);

        %% save the test vector
        fname = [st '_cross_' lower(pair_labels{p})];
        vars = { ...
            'in_station', 'in_pair', 'in_comp1', 'in_comp2', ...
            'set_alphas', 'set_agrid', 'set_white_min', 'set_k', ...
            'comp1_t', 'comp1_v0', 'comp1_w', 'comp1_nug', ...
            'comp1_Psel', 'comp1_wP', 'comp1_K', 'comp1_Qx', ...
            'comp1_alpha_eff', ...
            'comp2_t', 'comp2_v0', 'comp2_w', 'comp2_nug', ...
            'comp2_Psel', 'comp2_wP', 'comp2_K', 'comp2_Qx', ...
            'comp2_alpha_eff', ...
            'cross_Nc', 'cross_gam', 'cross_Dfix', 'cross_Sigma', ...
            'cross_fitted_lags', 'cross_periods_d', 'cross_lper', ...
            'daily_resid_corr', ...
            'cc_hw', 'cc_hc', 'cc_per', 'cc_rate_corr', 'cross_cov_cc', ...
            'plx_alpha', 'plx_theta_w', 'plx_wx', 'plx_per', ...
            'plx_rnorm', 'plx_rate_corr', 'cross_cov_plx'};
        save(fullfile(outdir, [fname '.mat']), vars{:}, '-v7');

        %% JSON summary
        J = struct( ...
            'station', in_station, ...
            'pair', in_pair, ...
            'comp1', in_comp1, ...
            'comp2', in_comp2, ...
            'n_epochs_comp1', numel(comp1_t), ...
            'n_epochs_comp2', numel(comp2_t), ...
            'common_grid_length_Nc', cross_Nc, ...
            'n_fitted_lags_auto', numel(lg), ...
            'n_fitted_lags_cross', numel(cross_fitted_lags), ...
            'n_etm_columns_comp1', size(a.A, 2), ...
            'n_etm_columns_comp2', size(e.A, 2), ...
            'daily_residual_correlation', daily_resid_corr, ...
            'common_periods_d', cross_periods_d', ...
            'comp1_auto_fit', struct( ...
                'white', comp1_nug, ...
                'power_law_weights', comp1_w', ...
                'periodic_periods_d', comp1_Psel', ...
                'effective_alpha', comp1_alpha_eff, ...
                'rate_sigma', sqrt(comp1_Qx(2, 2))), ...
            'comp2_auto_fit', struct( ...
                'white', comp2_nug, ...
                'power_law_weights', comp2_w', ...
                'periodic_periods_d', comp2_Psel', ...
                'effective_alpha', comp2_alpha_eff, ...
                'rate_sigma', sqrt(comp2_Qx(2, 2))), ...
            'constant_coherence', struct( ...
                'h_w', cc_hw, ...
                'h_c', cc_hc, ...
                'periodic_coefs', cc_per(:)', ...
                'rate_correlation', cc_rate_corr), ...
            'power_law_cross_spectrum', struct( ...
                'alpha_x', plx_alpha, ...
                'theta_w', plx_theta_w, ...
                'w_x', plx_wx, ...
                'periodic_coefs', plx_per(:)', ...
                'residual_norm_grid', plx_rnorm, ...
                'rate_correlation', plx_rate_corr));

        fid = fopen(fullfile(outdir, [fname '.json']), 'w');
        fprintf(fid, '%s\n', jsonencode(J, 'PrettyPrint', true));
        fclose(fid);

        t_pair = toc(tc_pair);
        fprintf('  %s %s: daily r=%+.3f, CC rate corr %+.3f (h_c=%+.3f), PLX rate corr %+.3f (alpha_x=%.3f) | %.1f s\n', ...
                upper(st), pair_labels{p}, daily_resid_corr, ...
                cc_rate_corr, cc_hc, plx_rate_corr, plx_alpha, t_pair);
    end

    fprintf('%s total: %.1f s\n', upper(st), toc(tc_st));
end
