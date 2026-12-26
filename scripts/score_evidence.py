"""Score a single unit's retrieval traces against alternative complete evidence sets."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def score_unit(run: dict, seq: int, groups: list[list[str]]) -> dict:
    if not groups or not all(g and all(isinstance(i, str) and i.strip() for i in g) for g in groups):
        raise ValueError("Provide at least one non-empty gold evidence group.")
    if run.get("status") != "COMPLETED":
        raise ValueError("Incomplete run. Report it separately.")
    units = [v for v in run["verdicts"] if v["seq_no"] == seq]
    if len(units) != 1:
        raise ValueError("Specify one existing unit by seq_no.")
    unit = units[0]
    rounds = [
        t for t in run["traces"] if t.get("sub_item_id") == unit["item_id"]
        and t["node_name"] in ("retriever_r1", "retriever_r2")
    ]
    rounds.sort(key=lambda t: t["round_no"])
    if [t["round_no"] for t in rounds] not in ([1], [1, 2]):
        raise ValueError("No unambiguous retrieval trace. Inline evidence is not retrieval.")

    def complete(t: dict) -> bool:
        payload = t.get("payload") or t.get("payload_json") or {}
        if "selected_ev_ids" not in payload:
            raise ValueError("Missing selected_ev_ids. Do not infer selection from top_candidates.")
        selected = set(payload["selected_ev_ids"][:5])
        return any(set(g) <= selected for g in groups)

    return {
        "seq_no": seq, "rounds": len(rounds),
        "first_complete_at_5": complete(rounds[0]),
        "final_complete_at_5": complete(rounds[-1]),
        "execution_error": unit.get("execution_error"),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="Run detail JSON exported from /api/runs/{run_id}")
    parser.add_argument("--seq", type=int, default=1)
    parser.add_argument("--group", action="append", nargs="+", required=True, help="Repeat for alternatives")
    args = parser.parse_args()
    try:
        print(json.dumps(score_unit(json.loads(args.run.read_text(encoding="utf-8-sig")), args.seq, args.group)))
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))
