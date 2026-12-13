"""Summarise prediction exposures without Qt or geometry calculations."""
from dataclasses import dataclass
import math
from typing import Optional

@dataclass(frozen=True)
class PredictionTimeEstimate:
    total_uamp: Optional[float]
    hours: Optional[float]
    incomplete_rows: int


def estimate_prediction_time(exposure_rows, divisor=80.0, banks=(1,2)):
    divisor=float(divisor)
    if not math.isfinite(divisor) or divisor <= 0:
        raise ValueError("Time estimate divisor must be positive and finite.")
    if any(bank not in (1,2) for bank in banks):
        raise ValueError("Select Bank 1 and/or Bank 2.")
    total=0.0;incomplete=0
    for row in exposure_rows:
        try:
            values=[float(row[bank-1]) for bank in banks]
        except (ValueError,TypeError,IndexError):
            incomplete+=1;continue
        if not values or any(not math.isfinite(value) or value<=0 for value in values):
            incomplete+=1;continue
        # Both banks collect simultaneously, so the larger exposure controls.
        total+=max(values)
    return PredictionTimeEstimate(None,None,incomplete) if incomplete else PredictionTimeEstimate(total,total/divisor,0)
