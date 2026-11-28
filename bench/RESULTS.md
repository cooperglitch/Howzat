# Howzat benchmark results

Execution accuracy on the held-out set (50 questions; 95% bootstrap CI). Within a table, all variants are scored on the same questions (n); questions lost to provider outages are excluded. See `bench/run.py` for the scoring rules. Each table uses one model throughout.

## gemini-3.5-flash-lite

| Variant | n | Exec. accuracy | 95% CI | Easy | Medium | Hard | Fixed by self-repair | Avg s | Avg tokens |
|---|---|---|---|---|---|---|---|---|---|
| Baseline (schema only) | 43 | **81%** | 70-93% | 90% | 95% | 57% | 0% | 5.8 | 2310 |
| Full − glossary | 43 | **86%** | 74-95% | 100% | 95% | 64% | 0% | 7.2 | 3845 |
| Full − entity linking | 43 | **91%** | 81-98% | 100% | 95% | 79% | 0% | 7.4 | 3708 |
| Full system | 43 | **91%** | 81-98% | 100% | 89% | 86% | 2% | 5.0 | 4865 |

## gpt-oss-120b

| Variant | n | Exec. accuracy | 95% CI | Easy | Medium | Hard | Fixed by self-repair | Avg s | Avg tokens |
|---|---|---|---|---|---|---|---|---|---|
| Full system | 50 | **94%** | 86-100% | 100% | 96% | 88% | 4% | 13.5 | 4727 |

