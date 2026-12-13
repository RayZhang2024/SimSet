"""Shared bank selectors, summaries and plots for acquisition calibration."""
import numpy as np
from PyQt5.QtWidgets import QComboBox


class BankSelector(QComboBox):
    def wheelEvent(self, event):
        event.ignore()


def set_calibration_bank(table, row, bank=None, scope="Both banks independently"):
    combo = BankSelector(table)
    combo.setObjectName(f"calibrationBank_{row}")
    if scope in ("Bank 1", "Bank 2"):
        expected = int(scope[-1])
        combo.addItem(scope, expected)
        if bank is not None and bank != expected:
            # Changing a profile's scope must not relabel existing observations.
            combo.addItem(f"Bank {bank} (outside profile)", bank)
            combo.setCurrentIndex(1)
            combo.setToolTip("This row belongs to the other bank. Remove it or explicitly reassign it before fitting.")
        else:
            combo.setEnabled(False)
    else:
        combo.addItem("Assign bank…", None)
        combo.addItem("Bank 1", 1)
        combo.addItem("Bank 2", 2)
        index = combo.findData(bank)
        combo.setCurrentIndex(max(index, 0))
    table.setCellWidget(row, 5, combo)


def set_estimation_bank(table, row, profile, bank=None):
    combo = BankSelector(table)
    combo.setObjectName(f"estimationBank_{row}")
    banks = profile.available_banks if profile is not None else ()
    for value in banks:
        combo.addItem(f"Bank {value}", value)
    if not banks:
        combo.addItem("Assign calibration banks first", None)
    combo.setEnabled(len(banks) > 1)
    index = combo.findData(bank)
    combo.setCurrentIndex(max(index, 0))
    table.setCellWidget(row, 5, combo)


def calibration_status(profile):
    if profile.requires_bank_assignment:
        return "Legacy calibration: assign every measurement to a bank and refit before prediction. Previous combined fits cannot be used as independent bank calibrations."
    lines = []
    for bank in profile.available_banks:
        curve = profile.for_bank(bank)
        lo, hi = curve.path_range_mm
        lines.append(f"Bank {bank}: {len(curve.observations)} measurements; path {lo:g}–{hi:g} mm; {curve.mode.replace('_', ' ')}")
        if curve.mu_per_mm is None:
            lines.append("  Only the measured path is available until mu is supplied or fitted.")
        else:
            lines.append(f"  Effective mu: {curve.mu_per_mm:.8g} mm^-1; RMS log residual: {curve.rms_log_residual or 0:.5g}")
            if curve.mu_per_mm < 0:
                lines.append("  Warning: negative fitted mu; review the measurements.")
    return "\n".join(lines)


def plot_bank_calibrations(profile, fit_axes, residual_axes, canvas):
    if fit_axes is None or residual_axes is None or canvas is None:
        return
    fit_axes.clear()
    residual_axes.clear()
    if profile.requires_bank_assignment:
        fit_axes.set_title("Assign calibration banks and refit")
    else:
        for bank, color in [(1, "#2563a9"), (2, "#dc2626")]:
            if bank not in profile.available_banks:
                continue
            curve = profile.for_bank(bank)
            paths = np.array([o.path_length_mm for o in curve.observations])
            logs = np.array([o.normalized_log_exposure() for o in curve.observations])
            fit_axes.plot(paths, logs, "o", color=color, label=f"Bank {bank} measurements")
            for observation, x, y in zip(curve.observations, paths, logs):
                fit_axes.annotate(observation.label, (x,y), xytext=(4,4), textcoords="offset points", fontsize=8)
            if curve.mu_per_mm is not None and curve.log_scale is not None:
                xs = np.linspace(max(0., paths.min()-1), paths.max()+1, 100)
                fit_axes.plot(xs, curve.log_scale + curve.mu_per_mm * xs, color=color, label=f"Bank {bank} fit (mu={curve.mu_per_mm:.5g})")
                residual_axes.plot(paths, logs-(curve.log_scale+curve.mu_per_mm*paths), "o", color=color)
        fit_axes.legend(loc="best")
        fit_axes.set_title(f"Independent bank calibrations: {profile.name}")
    fit_axes.set_ylabel("log(UAmp * V * uncertainty^2)")
    fit_axes.tick_params(axis="x", labelbottom=False)
    residual_axes.set_xlabel("Path length (mm)")
    residual_axes.set_ylabel("Residual")
    residual_axes.axhline(0., color="#94a3b8", linewidth=.8)
    canvas.draw_idle()
