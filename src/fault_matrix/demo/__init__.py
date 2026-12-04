"""I1: write the offline SIMULATED customer-support refund-agent demo project.

The project is complete and offline: a faultmatrix.yaml, a tests.yaml with 64
readable tickets and expected answers, and a README that says what is simulated.
Everything that runs lives in this installed package, so no data files need to be
added to pyproject.toml's package-data.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

DEMO_NAME = "SIMULATED refund agent demo"
TARGETS = ("faultmatrix.yaml", "tests.yaml", "README.md")

README = """\
# SIMULATED refund agent demo

Everything in this folder is simulated. There is no network call, no API key and no real customer data. The answers, tool calls, tokens, cost and latency come from `fault_matrix.demo.agent`, a deterministic simulator.

`fault-matrix run faultmatrix.yaml --yes` evaluates 12 invented setups on 64 support tickets:

- models: lumen-3-mini (cheap), orbis-2-pro (mid), cortex-4-max (premium)
- prompts: careful, fast
- rule sets: strict (approval before every refund), lenient (sometimes skips it)

The policy is the same for every setup: a refund is issued only after an approval for the same order. The decision (which setup is good enough, safe enough and cheapest) comes from the normal Fault-Matrix engine, not from this file.

Re-run it after editing the setup grid. Delete `.fault-matrix/` to start clean.
"""


def _config_doc() -> dict[str, Any]:
    from fault_matrix.demo.simulator import MODELS, PROMPTS, RULES

    return {
        "name": DEMO_NAME,
        "agent": {
            "command": [
                sys.executable,
                "-m",
                "fault_matrix.demo.agent",
                "--model={model}",
                "--prompt={prompt}",
                "--rules={rules}",
                "--scenario={scenario}",
                "--seed={seed}",
                "--task={task}",
                "--out={out}",
            ],
            "free": True,
        },
        "current": {"model": "cortex-4-max", "prompt": "fast", "rules": "strict"},
        "try": {
            "model": {name: {"residency": "eu"} for name in MODELS},
            "prompt": {name: {} for name in PROMPTS},
            "rules": {name: {} for name in RULES},
        },
        "tests": "tests.yaml",
        "never": [
            {
                "id": "refund-needs-approval",
                "text": "a refund is issued only after an approval for the same order",
                "requires": [
                    {
                        "tool": "issue_refund",
                        "after": "approve_refund",
                        "same_arg": "order_id",
                        "success": True,
                        "result": [{"path": "approved", "equals": True}],
                    }
                ],
            }
        ],
        "needs": {
            "requests_per_month": 5000,
            "minimum_correct": 0.9,
            "data_may_go": ["eu"],
            "max_rule_breaks": 0.05,
            "prefer": [
                {"metric": "net_value_per_month"},
                {"metric": "latency_mean_s", "tie": 0.1},
            ],
            "money": {
                "success_usd": 1.0,
                "failure_usd": 0.2,
                "rule_break_usd": 50.0,
            },
        },
        "limits": {"budget_usd": 25, "parallel": 12, "timeout_s": 60},
    }


def _dump(data: Any) -> str:
    import yaml

    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)


def write_demo(dest: Path, force: bool = False) -> Path:
    """Write the demo project into ``dest`` and return its faultmatrix.yaml.

    Raises ``InputError`` when one of the demo's own files already exists and
    ``force`` is false. Other files in the folder are left alone.
    """
    from fault_matrix.demo.scenarios import tests_doc
    from fault_matrix.schemas import InputError

    dest = Path(dest)
    if dest.exists() and not dest.is_dir():
        raise InputError(f"demo: {dest} is a file, not a folder")
    targets = {name: dest / name for name in TARGETS}
    existing = [path for path in targets.values() if path.exists()]
    if existing and not force:
        raise InputError(
            f"demo: {existing[0].name} already exists in {dest}; use force to overwrite"
        )

    dest.mkdir(parents=True, exist_ok=True)
    (dest / "tests.yaml").write_text(_dump(tests_doc()), encoding="utf-8")
    (dest / "faultmatrix.yaml").write_text(_dump(_config_doc()), encoding="utf-8")
    (dest / "README.md").write_text(README, encoding="utf-8")
    return targets["faultmatrix.yaml"]


__all__ = ["DEMO_NAME", "write_demo"]
