"""Sequential batch initialisation and conservative residual-based retry policy."""
from dataclasses import replace
from math import isfinite

from .batch_fitting import FitSeed, SpectrumFitRecord, SpectrumFitRequest
from .models import PawleyFitResult, PeakFitResult


def compatibility_key(request: SpectrumFitRequest) -> tuple:
    spectrum = request.spectrum
    # Unknown banks must not share seeds across unrelated source files.
    bank = spectrum.bank_number if spectrum.bank_number is not None else str(spectrum.source_path)
    return (bank, spectrum.calibration, request.phase, request.settings.__repr__(),
            request.display_axis, request.data_mode, request.selected_range)


def acceptable(record: SpectrumFitRecord) -> bool:
    result = record.result
    q = result.quality
    return (isinstance(result, (PeakFitResult, PawleyFitResult))
            and isfinite(q.rwp_percent) and q.rwp_percent >= 0
            and isfinite(q.chi_square) and q.chi_square >= 0
            and isfinite(result.fwhm) and result.fwhm > 0
            and bool(result.reflections if isinstance(result, PawleyFitResult) else result.components))


def seed_from_record(record: SpectrumFitRecord) -> FitSeed:
    result = record.result
    # Keep only actual shape parameters. Intensities and backgrounds are estimated anew.
    names = {"sig", "gam", "alp", "bet", "eta", "tail", "alpha", "beta", "fwhm",
             "fwhm0_d", "fwhm_d_slope", "hkl_broadening", "macrostrain"}
    profile = {k: float(v) for k, v in result.profile_parameters.items()
               if k in names and isfinite(float(v))}
    if isinstance(result, PawleyFitResult):
        width = (float(result.fwhm) if not any(k in profile for k in ("sig", "fwhm0_d")) else None)
        return FitSeed(profile, {}, None, width, dict(result.lattice_parameters))
    centres = {(c.reflection.h, c.reflection.k, c.reflection.l): float(c.centre)
               for c in result.components if c.reflection is not None and isfinite(c.centre)}
    single = (float(result.components[0].centre) if len(result.components) == 1
              and result.components[0].reflection is None else None)
    width = float(result.fwhm) if not any(k in profile for k in ("sig", "fwhm0_d")) else None
    return FitSeed(profile, centres, single, width, {})


def run_with_seed(request, previous, run_attempt, cancelled):
    """Return (status, payload, next acceptable record). Each attempt has its own timeout.

    A 50% Rwp increase (with a one percentage point floor) triggers an independent
    retry. A suspicious warm result is never used as the next seed.
    """
    if previous is None:
        status, payload = run_attempt(request)
        if status == "result" and acceptable(payload):
            return status, payload, payload
        return status, payload, None
    warm_request = replace(request, seed=seed_from_record(previous))
    status, payload = run_attempt(warm_request)
    if status == "cancelled" or cancelled():
        return "cancelled", "Batch fitting cancelled.", previous
    warm = replace(payload, initialisation="Previous fit") if status == "result" else None
    limit = max(1.0, previous.result.quality.rwp_percent * 1.5)
    if warm is not None and acceptable(warm) and warm.result.quality.rwp_percent <= limit:
        return "result", warm, warm
    retry_status, retry = run_attempt(request)
    if retry_status == "cancelled" or cancelled():
        return "cancelled", "Batch fitting cancelled.", previous
    if retry_status == "result" and acceptable(retry):
        retry = replace(retry, initialisation="Standard retry")
        if warm is None or not acceptable(warm) or retry.result.quality.rwp_percent <= warm.result.quality.rwp_percent:
            return "result", retry, retry
    if warm is not None and acceptable(warm):
        return "result", replace(warm, quality_note="Residual increased; inspect fit. Seed not propagated."), previous
    if retry_status == "result":
        return "result", replace(retry, initialisation="Standard retry", quality_note="Invalid quality metrics; inspect fit."), previous
    return retry_status, retry, previous
