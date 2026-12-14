"""一致性測試：同一組 SOUL，每個角色重複做 n 次「第 0 次投票」，看分數與理由是否穩定。

用法：uv run python poc/consistency.py <souls_dir> <bill> [--n 5]
"""
from __future__ import annotations

import argparse
import csv
import statistics
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from policysim import prompts
from policysim.bill import load_bill
from policysim.config import load_settings
from policysim.llm import OpenAIClient
from policysim.persona import load_souls
from policysim.rules import VoteParseError, parse_vote


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("souls_dir")
    ap.add_argument("bill")
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--out", default="poc/results/consistency.csv")
    args = ap.parse_args()

    settings = load_settings()
    client = OpenAIClient(settings)
    bill = load_bill(args.bill)
    personas = load_souls(Path(args.souls_dir))
    jobs = [(p, i) for p in personas for i in range(args.n)]

    def one(job):
        p, i = job
        out = client.complete(prompts.vote(bill, p, final=False, history=None, own_vote0=None))
        try:
            v = parse_vote(out, final=False)
            return p.id, i, v.score, v.reason
        except VoteParseError:
            return p.id, i, None, out[:200]

    with ThreadPoolExecutor(max_workers=max(1, settings.concurrency)) as pool:
        rows = list(pool.map(one, jobs))

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "run", "score", "reason"])
        w.writerows(rows)

    print(f"模型：{settings.model}，每個角色 {args.n} 次")
    print("| 角色 | 分數 | 平均 | 標準差 | 無效 |")
    print("|---|---|---|---|---|")
    for p in personas:
        scores = [r[2] for r in rows if r[0] == p.id and r[2] is not None]
        invalid = sum(1 for r in rows if r[0] == p.id and r[2] is None)
        mean = f"{statistics.fmean(scores):.2f}" if scores else "—"
        std = f"{statistics.pstdev(scores):.2f}" if scores else "—"
        print(f"| {p.id} | {', '.join(map(str, scores))} | {mean} | {std} | {invalid} |")


if __name__ == "__main__":
    main()
