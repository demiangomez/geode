function DCF = DCorrFn_PLN(n,alpha)
%DCorrFn_PLN.m  discrete correlation function for power law noise (PLN)
% PLN has power sprectral density P(f) such that (P/Po)=(fo/f)^alpha where
% fo is an (arbitrary) reference frequency and P(fo)=Po. This function
% computes the expected discrete correlation function (DCF) for a PLN
% vector of length n. 
%
% USAGE:    DCF = DCorrFn_PLN(n,alpha)
%           
% INPUT:    
%           n    length of PLN time series (number of samples)
%       alpha    exponent of the PLN, e.g. alpha=1 => flicker
%
% OUTPUT:  
%         DCF   discrete correlation function for PLN
%
% Note: this method is tuned to be most accurate for PL noise with alpha 
% fairly close to 1

% See also functions genPLNoise.m ,designPLNoise.m and samplePLNoise.m 

% version 1.0           Michael Bevis             27 August 2026

% set default value of empirical constant c used in MB's "method 5"
c=0.85;  %    nearly optimal for alpha=1

% choose frequency vector f so as to avoid f=0 (=> singular PSD) and  
% and reaching the Nyquist limit, but get close to both
f= (c*(1:n)/n + (1-c)*(0:n-1)/n)/2; % 
lPS = 1./f.^alpha;
PS=[lPS  fliplr(lPS)];
CF = ifft(PS);
CF = CF/CF(1);
DCF=real(CF(1:n)); % the discrete correlation function