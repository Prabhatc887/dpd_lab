"""Host-controlled burst adaptation with the compiled RTL simulator in the loop."""
import argparse
from pathlib import Path
import subprocess
import numpy as np
from experiment import transmit, fit, pa, metrics, quant, fixed, write_hex, read_hex, complex_iq

def run_burst(x, coeff, simulator="obj_dir/Vtb", workdir="."):
    iq, cq = quant(x, 14), quant(coeff, 12)
    expected, clips = fixed(iq, cq)
    print("Clipped output components in this burst:", clips)
    out = Path(workdir) / "out"
    out.mkdir(exist_ok=True)
    write_hex("input.hex", iq, out)
    write_hex("coeff.hex", cq, out)
    write_hex("expected.hex", expected, out)
    process = subprocess.run([str(Path(simulator).resolve())], cwd=workdir,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if process.returncode:
        raise RuntimeError(f"DPD simulation exited with {process.returncode}:\n{process.stdout}")
    iq_out = read_hex(out/"rtl.hex")
    np.testing.assert_array_equal(iq_out, expected)
    return complex_iq(iq_out)


def screen_update(x, ref, compression, current, candidate):
    """Accept a proposed update if validation EVM improves with zero clipping."""
    iq = quant(x, 14)
    current_words, _ = fixed(iq, quant(current, 12))
    candidate_words, clips = fixed(iq, quant(candidate, 12))
    current_evm = metrics(pa(complex_iq(current_words), compression), ref)[0]
    candidate_evm = metrics(pa(complex_iq(candidate_words), compression), ref)[0]
    accepted = candidate_evm < current_evm and clips == 0
    return accepted, current_evm, candidate_evm, clips


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--simulator", default="obj_dir/Vtb", help="Verilator testbench built for six terms")
    parser.add_argument("--screen-update", action="store_true", help="Validate the proposed update before use")
    args = parser.parse_args()
    train, _ = transmit(1)
    c_a = fit(train, pa(train, .60))
    capture, _ = transmit(3)
    u_capture = run_burst(capture, c_a, args.simulator)
    y_capture = pa(u_capture, .90)
    c_b = fit(u_capture, y_capture)
    label = "B updated"
    if args.screen_update:
        validation, validation_ref = transmit(5)
        accepted, old_evm, new_evm, clips = screen_update(validation, validation_ref, .90, c_a, c_b)
        action = "accepted" if accepted else "rejected"
        print(f"Update {action}. Validation EVM {old_evm:.3f}% → {new_evm:.3f}%, candidate clipped components {clips}.")
        if not accepted:
            c_b = c_a
            label = "B retained"
    probe, ref = transmit(4)
    for name, c, k in [("A trained", c_a, .60), ("B frozen", c_a, .90),
                       (label, c_b, .90)]:
        y = pa(run_burst(probe, c, args.simulator), k)
        print(name, "EVM %, ACLR L/R dB, relative power:", *metrics(y,ref))
