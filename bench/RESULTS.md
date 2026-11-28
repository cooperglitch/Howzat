# Howzat benchmark results

Execution accuracy on the held-out set (50 questions; 95% bootstrap CI). See `bench/run.py` for the scoring rules. Each table uses one model throughout.

## gemini-3.5-flash-lite

| Variant | n | Exec. accuracy | 95% CI | Easy | Medium | Hard | Fixed by self-repair | Avg s | Avg tokens |
|---|---|---|---|---|---|---|---|---|---|
| Baseline (schema only) | 50 | **0%** | 0-0% | 0% | 0% | 0% | 0% | 0.2 | 0 |
| Full − glossary | 50 | **0%** | 0-0% | 0% | 0% | 0% | 0% | 0.2 | 0 |
| Full − entity linking | 50 | **0%** | 0-0% | 0% | 0% | 0% | 0% | 0.1 | 0 |
| Full − few-shot retrieval | 50 | **0%** | 0-0% | 0% | 0% | 0% | 0% | 0.2 | 0 |
| Full − self-repair | 50 | **0%** | 0-0% | 0% | 0% | 0% | 0% | 0.2 | 0 |
| Full system | 50 | **0%** | 0-0% | 0% | 0% | 0% | 0% | 0.4 | 0 |

## gpt-oss-120b

| Variant | n | Exec. accuracy | 95% CI | Easy | Medium | Hard | Fixed by self-repair | Avg s | Avg tokens |
|---|---|---|---|---|---|---|---|---|---|
| Full system | 50 | **94%** | 86-100% | 100% | 96% | 88% | 4% | 13.5 | 4727 |

