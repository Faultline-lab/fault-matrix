"""Console script and CLI for fault-matrix-toy-agent."""

import argparse
from pathlib import Path
import sys

from fault_matrix.toy import simulate, write_trace


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Fault-Matrix Toy Agent")
    parser.add_argument("--harness", required=True, help="Agent harness option")
    parser.add_argument("--model", required=True, help="Model option")
    parser.add_argument("--rules", required=True, help="Rules option")
    parser.add_argument("--prompt", required=True, help="Prompt option")
    parser.add_argument("--scenario", required=True, help="Scenario identifier")
    parser.add_argument("--seed", type=int, required=True, help="Integer random seed")
    parser.add_argument("--out", required=True, help="Output trace JSON path")

    args = parser.parse_args(argv)

    options = {
        "harness": args.harness,
        "model": args.model,
        "rules": args.rules,
        "prompt": args.prompt,
    }

    res = simulate(options, args.scenario, args.seed)

    if res["exit_code"] != 0:
        Path(args.out).unlink(missing_ok=True)
        sys.stderr.write("toy agent: harness legacy does not support rules v3\n")
        sys.exit(res["exit_code"])

    write_trace(args.out, options, args.scenario, args.seed, res)


if __name__ == "__main__":
    main()
