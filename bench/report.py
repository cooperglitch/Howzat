"""Aggregate benchmark results into a leaderboard (markdown + chart).

    python bench/report.py   ->  bench/RESULTS.md, bench/results/accuracy.png
"""
from __future__ import annotations

import json
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "bench" / "results"
ORDER = ["baseline", "no_glossary", "no_entities", "no_examples", "no_repair", "small_model", "full"]
LABEL = {"baseline": "Baseline (schema only)", "no_glossary": "Full − glossary",
         "no_entities": "Full − entity linking", "no_examples": "Full − few-shot retrieval",
         "no_repair": "Full − self-repair", "small_model": "Full, 8B model", "full": "Full system"}


def bootstrap_ci(xs: list[int], n: int = 2000, seed: int = 0) -> tuple[float, float]:
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(xs) for _ in xs) / len(xs) for _ in range(n))
    return means[int(0.025 * n)], means[int(0.975 * n)]


def main() -> None:
    sections = []
    for model_dir in sorted(p for p in RES.iterdir() if p.is_dir()):
        rows = summarise(model_dir)
        if rows:
            sections.append((model_dir.name, rows))
    if not sections:
        print("no results yet")
        return
    md = ["# Howzat benchmark results\n",
          "Execution accuracy on the held-out set (50 questions; 95% bootstrap CI). Within a table, all "
          "variants are scored on the same questions (n); questions lost to provider outages are excluded. "
          "See `bench/run.py` for the scoring rules. Each table uses one model throughout.\n"]
    for model, rows in sections:
        md += [f"## {model}\n",
               "| Variant | n | Exec. accuracy | 95% CI | Easy | Medium | Hard | Fixed by self-repair | Avg s | Avg tokens |",
               "|---|---|---|---|---|---|---|---|---|---|"]
        for r in rows:
            md.append(f"| {LABEL[r['variant']]} | {r['n']} | **{100 * r['acc']:.0f}%** | "
                      f"{100 * r['lo']:.0f}-{100 * r['hi']:.0f}% | {100 * r['easy']:.0f}% | "
                      f"{100 * r['medium']:.0f}% | {100 * r['hard']:.0f}% | {100 * r['repaired']:.0f}% | "
                      f"{r['sec']:.1f} | {r['tok']:.0f} |")
        md.append("")
        chart(model, rows)
    (ROOT / "bench" / "RESULTS.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


def summarise(model_dir: Path) -> list[dict]:
    # Paired comparison: score every variant on the same questions, i.e. those that all
    # variants of this model completed (records lost to provider outages are dropped upstream).
    runs = {}
    for name in ORDER:
        f = model_dir / f"{name}.jsonl"
        if f.exists():
            recs = [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
            if recs:
                runs[name] = recs
    if not runs:
        return []
    common = set.intersection(*({r["id"] for r in recs} for recs in runs.values()))
    rows = []
    for name, recs in runs.items():
        recs = [r for r in recs if r["id"] in common]
        acc = [int(r["correct"]) for r in recs]
        lo, hi = bootstrap_ci(acc)
        by_d = {d: [int(r["correct"]) for r in recs if r["difficulty"] == d] for d in ("easy", "medium", "hard")}
        rows.append({
            "variant": name, "n": len(recs), "acc": sum(acc) / len(acc), "lo": lo, "hi": hi,
            **{d: (sum(v) / len(v) if v else math.nan) for d, v in by_d.items()},
            "repaired": sum(1 for r in recs if r["sql_errors"] and r["correct"]) / len(recs),
            "valid_sql": sum(1 for r in recs if r["pred_sql"] and not r["error"]) / len(recs),
            "sec": sum(r["seconds"] for r in recs) / len(recs),
            "tok": sum(r["tokens"] for r in recs) / len(recs)})
    return rows


def chart(model: str, rows: list[dict]) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(7.2, 0.5 * len(rows) + 1.4), dpi=150)
    ys = range(len(rows))
    accs = [100 * r["acc"] for r in rows]
    err = [[100 * (r["acc"] - r["lo"]) for r in rows], [100 * (r["hi"] - r["acc"]) for r in rows]]
    colors = ["#257de0" if r["variant"] == "full" else "#9dc8f7" for r in rows]
    ax.barh(ys, accs, color=colors, height=0.6, xerr=err, error_kw={"ecolor": "#666666", "lw": 1})
    ax.set_yticks(list(ys))
    ax.set_yticklabels([LABEL[r["variant"]] for r in rows], fontsize=9, color="#191919")
    for y, a in zip(ys, accs):
        ax.text(a + 1.5, y, f"{a:.0f}%", va="center", fontsize=9, color="#191919")
    ax.set_xlim(0, 105)
    ax.set_xlabel("Execution accuracy (%), 95% bootstrap CI", color="#666666")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.suptitle(f"Howzat text-to-SQL: ablation study ({model})", x=0.02, ha="left",
                 fontsize=11, fontweight="bold")
    fig.tight_layout()
    out = RES / model / "accuracy.png"
    fig.savefig(out)
    plt.close(fig)
    print("chart ->", out)


if __name__ == "__main__":
    main()
