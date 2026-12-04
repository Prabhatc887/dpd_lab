"""Compare the six- and eight-term DPD models at matched PA output power."""

import argparse
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from scipy.optimize import brentq

from compare import CUBIC_CROSS_TERMS, amplifier, cross_basis, gain_aligned_metrics
from experiment import complex_iq, fixed, quant, transmit
from feedback import run_burst

COMPRESSIONS = (0.45, 0.60, 0.90)
DRIVE_SCALES = (0.80, 1.00, 1.15)
TEST_SEEDS = (12, 13, 14, 15, 16)
MODELS = {"Six terms": (), "Eight terms": CUBIC_CROSS_TERMS}
POWER_TOLERANCE_DB = 0.01


@dataclass(frozen=True)
class Result:
    compression: float
    drive_scale: float
    seed: int
    model: str
    evm: float
    aclr_left: float
    aclr_right: float
    power_error_db: float
    clips: int


def train_models(compression):
    train, _ = transmit(10)
    observed = amplifier(train, compression)
    return {
        name: np.linalg.lstsq(cross_basis(observed, terms)[1:], train[1:], rcond=None)[0]
        for name, terms in MODELS.items()
    }


def match_power(x, target, compression, coeff, terms, fixed_point):
    """Set the DPD input gain to match the mean power of the bypassed PA."""
    if fixed_point:
        coeff_words = quant(coeff, 12)

        def predistort(scale):
            words, clips = fixed(quant(x * scale, 14), coeff_words)
            return complex_iq(words), clips
    else:
        matrix = cross_basis(x, terms)
        # Each column scales by the order of its basis term.
        orders = np.array([1, 3, 5, 1, 3, 5] + [3] * len(terms))

        def predistort(scale):
            return matrix @ (coeff * scale**orders), 0

    def power_error(scale):
        drive, _ = predistort(scale)
        return np.mean(abs(amplifier(drive, compression))**2) - target

    scale = brentq(power_error, 0.6, 1.4, xtol=1e-7)
    drive, clips = predistort(scale)
    return scale, amplifier(drive, compression), clips


def run_benchmark():
    bursts = {seed: transmit(seed, count=32) for seed in TEST_SEEDS}
    for compression in COMPRESSIONS:
        coefficients = train_models(compression)
        for drive_scale, (seed, (desired, ref)) in product(DRIVE_SCALES, bursts.items()):
            x = desired * drive_scale
            bypass = amplifier(x, compression)
            evm, left, right, target = gain_aligned_metrics(desired, bypass, ref)
            yield Result(compression, drive_scale, seed, "Bypass", evm, left, right, 0.0, 0)
            for name, terms in MODELS.items():
                for fixed_point, precision in ((False, "float"), (True, "fixed")):
                    _, y, clips = match_power(x, target, compression, coefficients[name], terms, fixed_point)
                    evm, left, right, power = gain_aligned_metrics(desired, y, ref)
                    error_db = 10 * np.log10(power / target)
                    if abs(error_db) > POWER_TOLERANCE_DB:
                        raise RuntimeError(f"Power mismatch of {error_db:.4f} dB for {name} {precision}")
                    yield Result(compression, drive_scale, seed, f"{name} ({precision})",
                                 evm, left, right, error_db, clips)


def print_summary(results):
    groups = {}
    for row in results:
        groups.setdefault(row.model, []).append(row)
    print(f"{'Model':<22} {'Mean EVM %':>10} {'Worst EVM %':>11} {'Mean ACLR L/R (dB)':>20} {'Clips':>6}")
    for name, rows in groups.items():
        evm = [row.evm for row in rows]
        left = np.mean([row.aclr_left for row in rows])
        right = np.mean([row.aclr_right for row in rows])
        print(f"{name:<22} {np.mean(evm):10.3f} {max(evm):11.3f} {left:9.2f} / {right:<8.2f} "
              f"{sum(row.clips for row in rows):6d}")
    max_error = max(abs(row.power_error_db) for rows in groups.values() for row in rows)
    print(f"Max PA power mismatch: {max_error:.3g} dB")


def verify_eight_term_rtl(simulator):
    """Run a 64-symbol matched-power case through the eight-term testbench."""
    compression = 0.60
    coeff = train_models(compression)["Eight terms"]
    x, ref = transmit(12)
    target = np.mean(abs(amplifier(x, compression))**2)
    scale, _, _ = match_power(x, target, compression, coeff, CUBIC_CROSS_TERMS, fixed_point=True)
    with TemporaryDirectory(prefix="dpd-rtl-") as workdir:
        drive = run_burst(x * scale, coeff, simulator, workdir)
    evm, left, right, _ = gain_aligned_metrics(x, amplifier(drive, compression), ref)
    print(f"RTL matched Python on {len(drive):,} samples. EVM {evm:.3f}%, ACLR {left:.2f}/{right:.2f} dB.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl", type=Path, help="Check a burst with a Verilator testbench built for eight terms")
    args = parser.parse_args()
    if args.rtl:
        verify_eight_term_rtl(args.rtl)
    else:
        print_summary(run_benchmark())
