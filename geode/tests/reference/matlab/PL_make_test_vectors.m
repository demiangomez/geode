%% PL_make_test_vectors.m
% Test vectors for porting the method (Part 2) to another code base: for each
% case, the inputs, every intermediate of the method and the final results, as
% flat variables in a MATLAB v7 file (readable with scipy.io.loadmat) plus a
% JSON summary of the key results. Output: ../../data/noise_vectors/ (geode/tests/data/noise_vectors,
% read by geode/tests/test_noise_covariance.py). Inputs: arg.saja_ppp.json, arg.igm1_igs20.json and
% toy_arma/results_real/naus_U_analysis.mat, next to this script (only the fields the generators read).
% sgs_Cg holds every sgs_Cg_step-th column of the projected grid cosines (sgs_Cg_cols, 1-based), not
% all of them: the full matrix is most of the file size.
% Cases (toy_arma/real_series.m): saja N, E, U (arg.saja_ppp.json, step-1 WLS with
% 1/obs_sigmas^2) and NAUS U (naus_U_analysis.mat, equal weights), both without the
% postseismic log term; IGM1 N, E, U (arg.igm1_igs20.json, ETM as fitted); and two toy
% series on the saja epochs with the toy ETM (E-like flicker 4 + white 1 mm^2; the
% second one with a 175-d sinusoid of amplitude 1.4 mm): realization 1 of
% PL_stepwise_toy_sinusoid.m (same seed and draw order). Both detection methods:
% stepwise grid search (fields sgs_*, gls_sgs, aeff_sgs) and joint harmonic fit (the
% adopted method; fields jhf_*, gls_jhf, aeff_jhf). Defaults of the method throughout,
% including the minimum white variance, (0.5 mm)^2 = 0.25 mm^2 for all components.

clc; clear; close all
here = fileparts(mfilename('fullpath'));
addpath(here, fullfile(here, 'toy_arma'));
outdir = fullfile(here, '..', '..', 'data', 'noise_vectors');
if ~exist(outdir, 'dir'), mkdir(outdir); end

cases = {};
for nm = {'saja N', 'saja E', 'saja U', 'NAUS U', 'igm1 N', 'igm1 E', 'igm1 U'}
    [t, A, y, p0] = real_series(nm{1});
    cases{end + 1} = struct('name', lower(strrep(nm{1}, ' ', '_')), 'label', nm{1}, 't', t, 'A', A, 'y', y, 'p0', p0, ...
                            'irate', 2, 'truth', struct(), 'wmin', 0.25); %#ok<SAGROW>
end
gp  = struct('type', 'json', 'file', fullfile(here, 'arg.saja_ppp.json'), 'comp', 2, 'crop', inf);
etm = struct('seasonal', true, 'jumps', 400, 'relax', [400 182.625], 'rate', 5);
[t, N] = toy_epochs(gp, 1095);  pos = t + 1;  [A, ~, irate, x_true] = toy_etm(t, etm);
Ls = chol(toeplitz(4 * DCorrFn_PLN(N, 1)'), 'lower');
rng(2);  s_full = Ls * randn(N, 1);  w_full = randn(N, 1);  ph = 2 * pi * rand;   % = realization 1 of PL_stepwise_toy_sinusoid.m (E-like)
nse = s_full(pos) + w_full(pos);
tru = struct('rate', x_true(irate), 'flicker_variance', 4, 'white_variance', 1);
cases{end + 1} = struct('name', 'toy_flicker', 'label', 'toy: flicker + white', 't', t, 'A', A, 'y', A * x_true + nse, ...
                        'p0', ones(numel(t), 1), 'irate', irate, 'truth', tru, 'wmin', 0.25);
tru.sinusoid_period_d = 175;  tru.sinusoid_amplitude_mm = 1.4;  tru.sinusoid_phase_rad = ph;
cases{end + 1} = struct('name', 'toy_flicker_175d', 'label', 'toy: flicker + white + 175-d sinusoid', 't', t, 'A', A, ...
                        'y', A * x_true + nse + 1.4 * cos(2 * pi * t / 175 + ph), 'p0', ones(numel(t), 1), 'irate', irate, 'truth', tru, 'wmin', 0.25);

set_alphas = 0.5:0.25:1.5;  set_k = 16;  set_share = 0.1;  set_eps = 1e-10;
% stepwise grid search
set_sgs_band = [0.2 4];  set_sgs_over = 5;  set_sgs_dchi2_min = 2;  set_sgs_snr_min = 7;
sgs_Cg_step = 8;   % columns of the projected grid cosines saved (every sgs_Cg_step-th, from the first)
opt = struct('snr_min', set_sgs_snr_min, 'dchi2_min', set_sgs_dchi2_min, 'band', set_sgs_band, 'over', set_sgs_over);
codes = {'accepted', 'snr', 'joint', 'zero'};
% joint harmonic fit
set_jhf_snr_min = 8;  set_jhf_cand_ratio = 1.5;  set_jhf_cand_sep = 2;  set_jhf_cand_max = 30;  set_jhf_keep_min = 0.5;
set_jhf_min_cycles = 2;  set_jhf_p_min = 365.25 / 4;  set_jhf_pad = 8;
set_jhf_taper_alpha = 0;   % no taper before the misfit FFT (joint_harmonic_fit has none; GeoDE's jhf_taper_alpha)
optj = struct('snr_min', set_jhf_snr_min, 'cand_ratio', set_jhf_cand_ratio, 'cand_sep', set_jhf_cand_sep, 'cand_max', set_jhf_cand_max, ...
              'keep_min', set_jhf_keep_min, 'min_cycles', set_jhf_min_cycles, 'p_min', set_jhf_p_min, 'pad', set_jhf_pad);
codes_j = {'accepted', 'below threshold', 'zero after refit', 'zero in harmonic fit', 'removed by final check'};

for ic = 1:numel(cases)
    c = cases{ic};  tc = tic;
    % ---- inputs ----
    in_t = c.t(:);  in_y = c.y(:);  in_A = c.A;  in_p0 = c.p0(:);  in_irate = c.irate;  in_name = c.label;
    set_white_min = c.wmin;  opt.nugget_min = c.wmin;  optj.nugget_min = c.wmin;   % minimum white variance: (0.5 mm)^2 = 0.25 mm^2
    nb = numel(set_alphas);
    N = in_t(end) + 1;  Tmax = floor(N / 2);  T1 = Tmax + 1;
    % ---- step 1: WLS ETM fit ----
    K0 = (in_A' * (in_p0 .* in_A)) \ (in_A' .* in_p0');
    s1_x0 = K0 * in_y;  s1_v0 = in_y - in_A * s1_x0;
    % ---- empirical covariance, basis, projection ----
    P = pair_setup(in_t, in_A, K0, Tmax);  Pf = pair_setup(in_t, in_A, K0, N - 1);
    cov_Ntau = P.Ntau;  cov_gam = pair_empcov(P, s1_v0);
    bas_Gb = zeros(N, nb);
    for j = 1:nb, bas_Gb(:, j) = DCorrFn_PLN(N, set_alphas(j))'; end
    bas_Gtf = pair_projavg(Pf, bas_Gb);  bas_htf = pair_projavg(Pf, [1; zeros(N - 1, 1)]);
    Gt = bas_Gtf(1:T1, :);  ht = bas_htf(1:T1);
    lags = geo_lags(set_k, Tmax)';
    % ---- unweighted fit, weight matrix, weighted reference fit ----
    f0 = pl_fit(cov_gam, Gt, ht, bas_Gb, lags, [], set_white_min);
    fit0_w = f0.w;  fit0_nugget = f0.nugget;
    sig_ct = bas_Gtf * f0.w + bas_htf * f0.nugget;
    Sig = ecov_sigma(P, lags, sig_ct);
    fA = pl_fit(cov_gam, Gt, ht, bas_Gb, lags, Sig, set_white_min);
    ref_w = fA.w;  ref_nugget = fA.nugget;
    Lix = abs(in_t - in_t') + 1;
    gA = toy_gls(in_y, in_A, Lix, fA.g, fA.nugget, in_irate, true);
    gls_ref = [gA.rate, gA.srate, gA.vf, gA.jitter];  gls_ref_x = gA.x;
    aA = pl_alpha_eff(fA.w, set_alphas, fA.nugget, N, set_share);
    aeff_ref = [aA.alpha, aA.fL, aA.fU, aA.loc_fL, aA.loc_fU, aA.band_empty, aA.at_nyquist];
    % ---- stepwise grid search ----
    o = stepwise_grid_search(cov_gam, Gt, ht, bas_Gb, lags, Sig, P, opt);
    ref_chi2 = o.steps(1).chi2;  ref_dof = o.steps(1).dof;
    sgs_fgrid = o.fgrid;  sgs_dchi2 = o.Tgrid;
    sgs_Cg_cols = (1:sgs_Cg_step:size(o.cand.Cg, 2))';  sgs_Cg = o.cand.Cg(:, sgs_Cg_cols);
    if ~isempty(o.cands.f)
        sgs_cand_f = o.cands.f;  sgs_cand_dchi2 = o.cands.dchi2;  sgs_cand_snr = o.cands.snr;  sgs_cand_dropone = o.cands.dropone;
        sgs_cand_outcome_code = cellfun(@(s) find(strcmp(codes, s)), o.cands.outcome);
    else
        sgs_cand_f = zeros(0, 1);  sgs_cand_dchi2 = zeros(0, 1);  sgs_cand_snr = zeros(0, 1);  sgs_cand_dropone = zeros(0, 1);  sgs_cand_outcome_code = zeros(0, 1);
    end
    sgs_fin_f = o.f_sel;  sgs_fin_periods_d = o.P_sel;  sgs_fin_w = o.fit.w(1:nb);  sgs_fin_wP = o.fit.w(nb+1:end);  sgs_fin_nugget = o.fit.nugget;
    sgs_fin_chi2 = o.steps(end).chi2;  sgs_fin_dof = o.steps(end).dof;  sgs_fin_snr = o.snr.ratio;  sgs_fin_survive = o.snr.survive;
    aS = pl_alpha_eff(sgs_fin_w, set_alphas, sgs_fin_nugget, N, set_share);
    aeff_sgs = [aS.alpha, aS.fL, aS.fU, aS.loc_fL, aS.loc_fU, aS.band_empty, aS.at_nyquist];
    gS = toy_gls(in_y, in_A, Lix, o.fit.g + o.Kc * sgs_fin_wP, sgs_fin_nugget, in_irate, true);
    gls_sgs = [gS.rate, gS.srate, gS.vf, gS.jitter];  gls_sgs_x = gS.x;  gls_sgs_red = gS.red;
    % ---- joint harmonic fit ----
    oj = joint_harmonic_fit(cov_gam, Gt, ht, bas_Gb, lags, Sig, P, optj);
    jhf_spec_f = oj.spec0.f;  jhf_spec_S = oj.spec0.S;  jhf_spec_sigma2_bin = oj.spec0.sigma2_bin;  jhf_spec_R = oj.spec0.R;
    jhf_cand_f0 = oj.cands.f0;  jhf_cand_f = oj.cands.f;  jhf_cand_snr = oj.cands.snr;  jhf_cand_w = oj.harm.w;
    jhf_cand_outcome_code = zeros(0, 1);  if ~isempty(oj.cands.f), jhf_cand_outcome_code = cellfun(@(s) find(strcmp(codes_j, s)), oj.cands.outcome); end
    jhf_harm_w = oj.harm.fit.w;  jhf_harm_nugget = oj.harm.fit.nugget;  jhf_harm_chi2 = oj.harm.fit.ssr;
    jhf_check_f_found = 365.25 ./ oj.check.P_found;  jhf_check_f_added = 365.25 ./ oj.check.P_added;  jhf_check_R = oj.check.spec.R;
    jhf_n_skip = oj.n_skip;
    jhf_fin_f = oj.f_sel;  jhf_fin_periods_d = oj.P_sel;  jhf_fin_w = oj.fit.w(1:nb);  jhf_fin_wP = oj.fit.w(nb+1:end);  jhf_fin_nugget = oj.fit.nugget;
    jhf_fin_chi2 = oj.fit.ssr;  jhf_fin_dof = oj.dof;  jhf_fin_snr = oj.snr;  jhf_fin_survive = oj.Cc(1, :)';
    aJ = pl_alpha_eff(jhf_fin_w, set_alphas, jhf_fin_nugget, N, set_share);
    aeff_jhf = [aJ.alpha, aJ.fL, aJ.fU, aJ.loc_fL, aJ.loc_fU, aJ.band_empty, aJ.at_nyquist];
    gJ = toy_gls(in_y, in_A, Lix, oj.fit.g + oj.Kc * jhf_fin_wP, jhf_fin_nugget, in_irate, true);
    gls_jhf = [gJ.rate, gJ.srate, gJ.vf, gJ.jitter];  gls_jhf_x = gJ.x;  gls_jhf_red = gJ.red;
    jhf_C_lag = oj.fit.g + oj.Kc * jhf_fin_wP;  jhf_C_lag(1) = jhf_C_lag(1) + jhf_fin_nugget;   % covariance function of C, lags 0..N-1
    clear Lix
    t_case = toc(tc);
    vars = {'in_t', 'in_y', 'in_A', 'in_p0', 'in_irate', 'in_name', 'set_alphas', 'set_k', 'set_share', 'set_eps', 'set_white_min', ...
            'set_sgs_band', 'set_sgs_over', 'set_sgs_dchi2_min', 'set_sgs_snr_min', 'set_jhf_snr_min', 'set_jhf_cand_ratio', ...
            'set_jhf_cand_sep', 'set_jhf_cand_max', 'set_jhf_keep_min', 'set_jhf_min_cycles', 'set_jhf_p_min', 'set_jhf_pad', 'set_jhf_taper_alpha', ...
            'N', 'Tmax', 's1_x0', 's1_v0', 'cov_Ntau', 'cov_gam', 'bas_Gb', 'bas_Gtf', 'bas_htf', 'lags', 'fit0_w', 'fit0_nugget', ...
            'sig_ct', 'Sig', 'ref_w', 'ref_nugget', 'ref_chi2', 'ref_dof', 'aeff_ref', 'gls_ref', 'gls_ref_x', ...
            'sgs_fgrid', 'sgs_dchi2', 'sgs_Cg', 'sgs_Cg_cols', 'sgs_cand_f', 'sgs_cand_dchi2', 'sgs_cand_snr', 'sgs_cand_dropone', 'sgs_cand_outcome_code', ...
            'sgs_fin_f', 'sgs_fin_periods_d', 'sgs_fin_w', 'sgs_fin_wP', 'sgs_fin_nugget', 'sgs_fin_chi2', 'sgs_fin_dof', ...
            'sgs_fin_snr', 'sgs_fin_survive', 'aeff_sgs', 'gls_sgs', 'gls_sgs_x', 'gls_sgs_red', ...
            'jhf_spec_f', 'jhf_spec_S', 'jhf_spec_sigma2_bin', 'jhf_spec_R', 'jhf_cand_f0', 'jhf_cand_f', 'jhf_cand_snr', 'jhf_cand_w', ...
            'jhf_cand_outcome_code', 'jhf_harm_w', 'jhf_harm_nugget', 'jhf_harm_chi2', 'jhf_check_f_found', 'jhf_check_f_added', 'jhf_n_skip', 'jhf_check_R', ...
            'jhf_fin_f', 'jhf_fin_periods_d', 'jhf_fin_w', 'jhf_fin_wP', 'jhf_fin_nugget', 'jhf_fin_chi2', 'jhf_fin_dof', 'jhf_fin_snr', ...
            'jhf_fin_survive', 'aeff_jhf', 'gls_jhf', 'gls_jhf_x', 'gls_jhf_red', 'jhf_C_lag'};
    save(fullfile(outdir, [c.name '.mat']), vars{:}, '-v7');
    % ---- JSON summary ----
    J = struct('case', c.label, 'file', [c.name '.mat'], 'white_noise_floor_mm2', set_white_min, 'n_epochs', numel(in_t), 'span_days_N', N, 'tau_max', Tmax, ...
               'n_fitted_lags', numel(lags), 'n_etm_columns', size(in_A, 2), ...
               'unweighted_fit', struct('w', fit0_w', 'white', fit0_nugget), ...
               'reference_fit', struct('w', ref_w', 'white', ref_nugget, 'chi2', ref_chi2, 'dof', ref_dof), ...
               'gls_reference', struct('rate', gls_ref(1), 'sigma', gls_ref(2), 'factors_colored_white_whole', gls_ref(3:5)), ...
               'effective_alpha_reference', aeff_ref(1), ...
               'joint_harmonic_fit', struct( ...
                   'candidates', struct('period_d', (365.25 ./ jhf_cand_f)', 'period_before_refinement_d', (365.25 ./ jhf_cand_f0)', ...
                                        'snr_harmonic_fit', jhf_cand_snr', 'variance_harmonic_fit', jhf_cand_w', 'outcome', {codes_j(jhf_cand_outcome_code)}), ...
                   'final_check', struct('found_period_d', (365.25 ./ jhf_check_f_found)', 'added_period_d', (365.25 ./ jhf_check_f_added)'), ...
                   'refinement_shifts_skipped', jhf_n_skip, ...
                   'final_fit', struct('periods_d', jhf_fin_periods_d', 'w', jhf_fin_w', 'w_periodic', jhf_fin_wP', 'white', jhf_fin_nugget, ...
                                       'chi2', jhf_fin_chi2, 'dof', jhf_fin_dof, 'snr', jhf_fin_snr', 'survive_kt0', jhf_fin_survive'), ...
                   'effective_alpha', aeff_jhf(1), ...
                   'gls', struct('rate', gls_jhf(1), 'sigma', gls_jhf(2), 'factors_colored_white_whole', gls_jhf(3:5), 'redundancy_colored_white', gls_jhf_red)), ...
               'stepwise_grid_search', struct('n_candidate_frequencies', numel(sgs_fgrid), ...
                   'candidates', struct('period_d', (365.25 ./ sgs_cand_f)', 'dchi2', sgs_cand_dchi2', 'snr', sgs_cand_snr', ...
                                        'dropone_dchi2', sgs_cand_dropone', 'outcome', {codes(sgs_cand_outcome_code)}), ...
                   'final_fit', struct('periods_d', sgs_fin_periods_d', 'w', sgs_fin_w', 'w_periodic', sgs_fin_wP', 'white', sgs_fin_nugget, ...
                                       'chi2', sgs_fin_chi2, 'dof', sgs_fin_dof, 'snr', sgs_fin_snr', 'survive_kt0', sgs_fin_survive'), ...
                   'effective_alpha', aeff_sgs(1), ...
                   'gls', struct('rate', gls_sgs(1), 'sigma', gls_sgs(2), 'factors_colored_white_whole', gls_sgs(3:5), 'redundancy_colored_white', gls_sgs_red)), ...
               'truth', c.truth, 'matlab_seconds', t_case);
    fid = fopen(fullfile(outdir, [c.name '.json']), 'w');  fprintf(fid, '%s\n', jsonencode(J, 'PrettyPrint', true));  fclose(fid);
    fprintf('%-18s n %5d N %5d K %3d | stepwise %-28s rate %7.3f +- %.3f | joint %-36s rate %7.3f +- %.3f | %.1f s\n', c.name, numel(in_t), N, ...
            numel(lags), mat2str(round(sgs_fin_periods_d')), gls_sgs(1), gls_sgs(2), mat2str(round(jhf_fin_periods_d')), gls_jhf(1), gls_jhf(2), t_case);
end
