"""命令列介面：policysim run / policysim resume。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

from .bill import load_bill
from .llm import LLMError
from .persona import REVIEW_CHECKLIST, load_souls, souls_digest, write_souls
from .report import analyze, render_report, summarize, write_votes_csv
from .simulation import generate_personas, run_simulation
from .transcript import Transcript

K_RANGE = (1, 12)
R_RANGE = (1, 5)
DEFAULT_K = 6
DEFAULT_R = 2


class UsageError(Exception):
    pass


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="policysim", description="政策多角色模擬器")
    sub = ap.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="開始一次新的模擬")
    run.add_argument("bill", help="法案檔案（.pdf / .txt / .md）")
    run.add_argument("-k", type=int, default=None, help=f"關係人種類數（預設 {DEFAULT_K}，上限 {K_RANGE[1]}）")
    run.add_argument("-R", type=int, default=None, help=f"討論回合數（預設 {DEFAULT_R}，上限 {R_RANGE[1]}）")
    run.add_argument("--yes", action="store_true", help="跳過人工確認 SOUL")
    run.add_argument("--souls", help="直接使用既有的 SOUL 資料夾，跳過產生步驟")
    run.add_argument("--out", default="runs", help="輸出資料夾（預設 runs）")
    res = sub.add_parser("resume", help="接續中斷的模擬")
    res.add_argument("run_dir")
    res.add_argument("--yes", action="store_true", help="跳過人工確認 SOUL")
    return ap


def _bill_title(text: str, fallback: str) -> str:
    m = re.search(r"「([^」]*草案)」", text.replace("\n", ""))
    return m.group(1) if m else fallback


def _save_meta(run_dir: Path, meta: dict) -> None:
    tmp = run_dir / "meta.json.tmp"
    with tmp.open("w", encoding="utf-8") as f:
        f.write(json.dumps(meta, ensure_ascii=False, indent=2))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, run_dir / "meta.json")


def _check_range(name: str, value: int, lo_hi: tuple[int, int]) -> None:
    if not lo_hi[0] <= value <= lo_hi[1]:
        raise UsageError(f"{name} 必須介於 {lo_hi[0]} 到 {lo_hi[1]} 之間（收到 {value}）")


def _load_reviewed(run_dir: Path, meta: dict, review: str) -> None:
    personas = load_souls(run_dir / "souls")
    _check_range("角色數", len(personas), K_RANGE)
    meta.update(stage="reviewed", souls_review=review, k_actual=len(personas),
                souls_sha256=souls_digest(run_dir / "souls"))
    _save_meta(run_dir, meta)


def _new_run(args, model: str) -> tuple[Path, dict]:
    k = DEFAULT_K if args.k is None else args.k
    R = DEFAULT_R if args.R is None else args.R
    _check_range("k", k, K_RANGE)
    _check_range("R", R, R_RANGE)
    try:
        bill = load_bill(args.bill)
    except (FileNotFoundError, ValueError) as e:
        raise UsageError(f"無法讀取法案：{e}") from e
    run_dir = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M%S")
    n = 2
    while run_dir.exists():
        run_dir = run_dir.with_name(f"{run_dir.name.split('_')[0]}_{n}")
        n += 1
    run_dir.mkdir(parents=True)
    (run_dir / "bill.txt").write_text(bill, encoding="utf-8")
    meta = {"bill_path": str(args.bill), "bill_title": _bill_title(bill, Path(args.bill).stem),
            "bill_sha256": hashlib.sha256(bill.encode()).hexdigest(), "k_requested": k, "R": R,
            "model": model, "stage": "new", "gen_try": 0, "souls_review": None, "souls_sha256": None,
            "k_actual": None, "started_at": datetime.now().isoformat(timespec="seconds")}
    if args.souls:
        # 先複製並驗證完成，才寫入 meta.json；中途失敗不留下可接續的半成品
        try:
            shutil.copytree(args.souls, run_dir / "souls")
            _load_reviewed(run_dir, meta, "使用既有 SOUL（--souls）")
        except (OSError, ValueError, UsageError) as e:
            shutil.rmtree(run_dir, ignore_errors=True)
            raise UsageError(f"無法使用 --souls：{e}") from e
    else:
        _save_meta(run_dir, meta)
    return run_dir, meta


def _advance(run_dir: Path, meta: dict, client, input_fn, yes: bool, concurrency: int) -> Path:
    transcript = Transcript(run_dir / "transcript.jsonl")
    transcript.model = meta["model"]
    bill = (run_dir / "bill.txt").read_text(encoding="utf-8")
    souls_dir = run_dir / "souls"

    if meta["stage"] == "new":
        key = "personas" if meta["gen_try"] == 0 else f"personas-{meta['gen_try']}"
        try:
            personas = generate_personas(client, transcript, bill, meta["k_requested"], key=key)
        except ValueError as e:
            meta["gen_try"] += 1  # 下次接續時重新產生，而不是重播失敗的回應
            _save_meta(run_dir, meta)
            raise LLMError(f"模型沒有產生合格的角色清單：{e}") from e
        if souls_dir.exists():
            shutil.rmtree(souls_dir)
        write_souls(personas, souls_dir)
        meta["stage"] = "generated"
        _save_meta(run_dir, meta)

    if meta["stage"] == "generated":
        print(f"已產生 {len(list(souls_dir.glob('*.md')))} 份角色人設（SOUL）：")
        for f in sorted(souls_dir.glob("*.md")):
            print(f"  {f}")
        print()
        print(REVIEW_CHECKLIST)
        if yes:
            review = "已跳過（--yes）"
        else:
            input_fn("編輯完成後按 Enter 繼續…")
            review = "人工確認"
        try:
            _load_reviewed(run_dir, meta, review)
        except ValueError as e:
            raise UsageError(f"SOUL 有問題，請修正後執行 policysim resume {run_dir}：{e}") from e

    if meta["stage"] == "reviewed":
        if souls_digest(souls_dir) != meta["souls_sha256"]:
            raise UsageError("確認後 SOUL 檔被修改過，無法接續（會混用不同人設的結果）。請開新的模擬。")
        personas = load_souls(souls_dir)
        result = run_simulation(client, transcript, bill, personas, meta["R"], concurrency=concurrency)
        analysis = analyze(result)
        summary_md, missing = summarize(client, transcript, bill, result, analysis)
        write_votes_csv(analysis, run_dir / "votes.csv")
        report = render_report(bill_title=meta["bill_title"],
                               meta={"k": meta["k_actual"], "R": meta["R"], "model": meta["model"],
                                     "souls_review": meta["souls_review"]},
                               analysis=analysis, summary_md=summary_md, summary_missing=missing)
        (run_dir / "report.md").write_text(report, encoding="utf-8")
        meta["stage"] = "done"
        meta["finished_at"] = datetime.now().isoformat(timespec="seconds")
        _save_meta(run_dir, meta)

    return run_dir / "report.md"


def main(argv: list[str] | None = None, *, client=None, model: str | None = None, input_fn=input) -> int:
    args = _parser().parse_args(argv)
    concurrency = 1
    if client is None:
        from .config import load_settings
        from .llm import OpenAIClient
        try:
            settings = load_settings()
        except ValueError as e:
            print(f"設定錯誤：{e}", file=sys.stderr)
            return 2
        client = OpenAIClient(settings)
        model = model or settings.model
        concurrency = settings.concurrency
    model = model or "fake"

    run_dir: Path | None = None
    try:
        if args.cmd == "run":
            run_dir, meta = _new_run(args, model)
        else:
            run_dir = Path(args.run_dir)
            if not (run_dir / "meta.json").exists():
                raise UsageError(f"{run_dir} 不是模擬輸出資料夾（找不到 meta.json）")
            meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
            bill_now = (run_dir / "bill.txt").read_text(encoding="utf-8")
            if hashlib.sha256(bill_now.encode()).hexdigest() != meta["bill_sha256"]:
                raise UsageError("bill.txt 在模擬開始後被修改過，無法接續（會混用不同版本法案的結果）。")
            if meta["model"] != model:
                raise UsageError(f"這次模擬使用模型 {meta['model']}，目前設定是 {model}；請改回原模型再接續。")
        print(f"輸出資料夾：{run_dir}")
        report = _advance(run_dir, meta, client, input_fn, args.yes, concurrency)
    except UsageError as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 2
    except LLMError as e:
        print(f"模型呼叫失敗：{e}", file=sys.stderr)
        if run_dir:
            print(f"可用 policysim resume {run_dir} 接續", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        print(f"\n已中斷。可用 policysim resume {run_dir} 接續", file=sys.stderr)
        return 130
    print(f"報告：{report}")
    return 0
