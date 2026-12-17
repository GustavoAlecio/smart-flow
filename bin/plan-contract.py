#!/usr/bin/env python3
"""
The architecture contract the cycle's G1 checks conformance against: the approved plan gate's map
and the decisions recorded in the plan stage, from the cycle's report.json.

  plan-contract.py --workflow-dir W   -> JSON {map, decisions} on stdout; {} when the plan has none
"""
import argparse
import json
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workflow-dir", required=True)
    a = ap.parse_args()
    try:
        report = json.loads((Path(a.workflow_dir) / "report.json").read_text())
    except (OSError, json.JSONDecodeError):
        print("{}")
        return
    plan = next((s for s in report.get("stages", []) if s.get("stage") == "plan"), None) or {}
    out = {}
    gate_map = (plan.get("gate") or {}).get("map")
    if gate_map:
        out["map"] = gate_map
    decisions = [d.get("text_md", "").strip() for d in plan.get("decisions", []) if d.get("text_md")]
    if decisions:
        out["decisions"] = decisions
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
