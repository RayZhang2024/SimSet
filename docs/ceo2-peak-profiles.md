# Comparing CeO2 calibration peak functions

In **Create raw ENGIN-X calibration**, select a peak function before processing both banks. The default is Open GENIE Voigt + exponential. The choice applies to the individual CeO2 fits in both calibration passes and both banks. Changing it clears the processed result, so process again before saving. The selected key is recorded in the calibration JSON. Older files without a key use the historical default.

The symmetric pseudo-Voigt is useful as a comparison. The GSAS back-to-back PV and GSAS-II TOF double-exponential PV options use the profile implementations in SimSet. They are numerical approximations and have not been demonstrated equivalent to native GSAS or GSAS-II. The separate whole-pattern diagnostic fit retains its existing profile.

The green marker is the fitted position parameter used for calibration. The purple dotted marker is the maximum of the fitted peak component on the sampled fit grid, after subtracting the background. The displayed difference is maximum minus position in microseconds. Sampling and the fit window limit the precision of this diagnostic. The marker is omitted for an invalid, flat or boundary maximum.

An asymmetric profile can have a maximum away from its position parameter. Compare residuals, accepted peaks, uncertainties and DIFC/DIFA/TZERO across both banks using the same input data and ToF limits. A visually symmetric peak alone does not establish which calibration is most accurate. Independent reference validation remains necessary.
