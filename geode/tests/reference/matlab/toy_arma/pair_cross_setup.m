function X = pair_cross_setup(PN, PE, offN, offE, Tmax)
%PAIR_CROSS_SETUP  Lag-pair structure of two components on a common daily grid (prototype).
%
%   X = pair_cross_setup(PN, PE, offN, offE, Tmax)
%
% INPUT
%   PN, PE      pair_setup outputs of the two components (each on its own grid,
%               day 0 = its first kept epoch)
%   offN, offE  offsets (days) of those grids on the common grid
%   Tmax        largest |lag| returned by the cross pair averages
%
% Signed lags tau = -Tmax..Tmax (row tau + Tmax + 1) between epoch i of the first
% component and epoch l of the second, tau = t_l - t_i. Fields: grid length Nc, FFT
% length L, masks wN, wE, pair counts Ncr, the grid ETM and step-1 estimator of
% both components and their transforms, and XiNE(tau, (m-1)*uN + k) =
% sum_i A_N(i,k) A_E(i+tau,m) for the pair sums of A_N*G*A_E'.

posN = PN.pos(:) + offN;  posE = PE.pos(:) + offE;  Nc = max(posN(end), posE(end));
pwN = true(numel(posN), 1);  if isfield(PN, 'pw'), pwN = PN.pw; end      % epochs that enter the pairs
pwE = true(numel(posE), 1);  if isfield(PE, 'pw'), pwE = PE.pw; end
L  = 2^nextpow2(2 * Nc);
uN = PN.u;  uE = PE.u;
wN = zeros(Nc, 1);  wN(posN(pwN)) = 1;  wE = zeros(Nc, 1);  wE(posE(pwE)) = 1;
sg = @(x) [x(L-Tmax+1:L); x(1:Tmax+1)];                  % circular -> tau = -Tmax..Tmax
Ncr = round(sg(real(ifft(conj(fft(wN, L)) .* fft(wE, L)))));
AfN = zeros(Nc, uN);  AfN(posN(pwN), :) = PN.A(pwN, :);  KfN = zeros(Nc, uN);  KfN(posN, :) = PN.K0';
AfE = zeros(Nc, uE);  AfE(posE(pwE), :) = PE.A(pwE, :);  KfE = zeros(Nc, uE);  KfE(posE, :) = PE.K0';
FAN = fft(AfN, L);  FKN = fft(KfN, L);  FAE = fft(AfE, L);  FKE = fft(KfE, L);
XiNE = zeros(2 * Tmax + 1, uN * uE);
for m = 1:uE
    for k = 1:uN
        XiNE(:, (m - 1) * uN + k) = sg(real(ifft(conj(FAN(:, k)) .* FAE(:, m))));
    end
end
X = struct('Nc', Nc, 'L', L, 'Tmax', Tmax, 'posN', posN, 'posE', posE, 'pwN', pwN, 'pwE', pwE, 'wN', wN, 'wE', wE, 'Ncr', Ncr, ...
           'FAN', FAN, 'FKN', FKN, 'FAE', FAE, 'FKE', FKE, 'KfE', KfE, 'XiNE', XiNE, 'uN', uN, 'uE', uE);
end
