"""附和現象測試：用同一組 SOUL 分別跑 R=1 與 R=3，比較討論前後的分歧度。

用法：uv run python poc/compare_rounds.py <souls_dir> <bill> [--rounds 1 3]
"""
from __future__ import annotations

import argparse
import csv
import statistics
from pathlib import Path

from policysim.cli import main as policysim_main


def stats(path: Path):
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
    s0 = [int(r["score0"]) for r in rows if r["score0"]]
    sf = [int(r["score_final"]) for r in rows if r["score_final"]]
    changed = [r["id"] for r in rows if r["delta"] not in ("0", "無法計算")]
    return statistics.pstdev(s0), statistics.pstdev(sf), statistics.fmean(s0), statistics.fmean(sf), changed


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("souls_dir")
    ap.add_argument("bill")
    ap.add_argument("--rounds", type=int, nargs="+", default=[1, 3])
    ap.add_argument("--out", default="poc/results/rounds")
    args = ap.parse_args()

    print("| R | 平均（前→後） | 標準差（前→後） | 改票角色 | 報告 |")
    print("|---|---|---|---|---|")
    for R in args.rounds:
        out = Path(args.out) / f"R{R}"
        code = policysim_main(["run", args.bill, "-R", str(R), "--souls", args.souls_dir, "--out", str(out)])
        if code != 0:
            print(f"| {R} | 執行失敗（代碼 {code}） | | | |")
            continue
        run = sorted(d for d in out.iterdir() if d.is_dir())[-1]
        std0, stdf, m0, mf, changed = stats(run / "votes.csv")
        print(f"| {R} | {m0:.2f} → {mf:.2f} | {std0:.2f} → {stdf:.2f} | {', '.join(changed) or '無'} | "
              f"{run / 'report.md'} |")


if __name__ == "__main__":
    main()
