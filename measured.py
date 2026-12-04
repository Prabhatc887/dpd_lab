"""Identify a PA from aligned I/Q captures and score it on held-out output."""

import argparse
import csv
from pathlib import Path

import numpy as np

from compare import CUBIC_CROSS_TERMS, cross_basis


def load_iq(path):
    with path.open(newline="", encoding="utf-8-sig") as handle:
        header = next(csv.reader(handle), [])
        if [column.strip().upper() for column in header] != ["I", "Q"]:
            raise ValueError(f"Expected I,Q columns in {path}")
        iq = np.loadtxt(handle, delimiter=",", ndmin=2)
    if iq.shape[1] != 2 or iq.shape[0] < 2 or not np.isfinite(iq).all():
        raise ValueError(f"Expected at least two rows of finite I/Q samples in {path}")
    return iq[:, 0] + 1j*iq[:, 1]


def load_pair(directory, split):
    drive = load_iq(directory / f"{split}_input.csv")
    observed = load_iq(directory / f"{split}_output.csv")
    if drive.shape != observed.shape:
        raise ValueError(f"The {split} input and output must have the same sample count")
    return drive, observed


def evaluate_capture(directory):
    """Return held-out waveform NMSE (dB) for three forward PA models."""
    directory = Path(directory)
    train, train_out = load_pair(directory, "train")
    test, test_out = load_pair(directory, "test")
    scale = np.sqrt(np.mean(abs(train)**2))
    test_power = np.mean(abs(test_out[1:])**2)
    if len(train) < 9 or scale == 0 or test_power == 0:
        raise ValueError("Need at least nine training samples and nonzero input and test output power")

    fit_matrix = cross_basis(train / scale, CUBIC_CROSS_TERMS)[1:]
    test_matrix = cross_basis(test / scale, CUBIC_CROSS_TERMS)[1:]
    results = {}
    for name, terms in (("Linear gain", 1), ("Six terms", 6), ("Eight terms", 8)):
        coeff = np.linalg.lstsq(fit_matrix[:, :terms], train_out[1:], rcond=None)[0]
        prediction = test_matrix[:, :terms] @ coeff
        ratio = np.mean(abs(prediction - test_out[1:])**2) / test_power
        results[name] = 10 * np.log10(ratio) if ratio > 0 else -np.inf
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Folder with aligned train/test input and output CSV pairs")
    for model, nmse in evaluate_capture(parser.parse_args().directory).items():
        print(f"{model:<12} {nmse:8.2f} dB test NMSE")
