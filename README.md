# Howzat

**Ask cricket questions in plain English. An LLM agent resolves the players, writes SQL over 3.35 million
ball-by-ball deliveries, checks its own result, and shows the query behind every answer.**

**Live demo:** https://howzat-600j.onrender.com  (free hosting: the first visit after idle takes ~1 min to wake up)

> *"Bumrah's economy in IPL death overs since 2022"* · *"How many times has Rashid Khan dismissed Virat
> Kohli?"* · *"Smriti Mandhana's runs by year in women's T20Is"*

Data: every IPL, T20I and ODI match on [Cricsheet](https://cricsheet.org) (men's and women's):
**10,396 matches, 3,347,728 deliveries, 9,683 players**, rebuilt daily.

![Howzat answering a season-by-season question](docs/desktop.png)

## Why this is hard (and what Howzat does about it)

| Failure mode of text-to-SQL on domain data | Howzat's fix |
|---|---|
| **Names**: data says `V Kohli`, `JJ Bumrah`; users say "Virat", "bumra", "Hitman"; 84 names are shared by different players | `find_entity` tool: nicknames, surname + initial agreement, typo tolerance, popularity prior, candidates returned with years and teams |
| **Domain rules**: wides aren't balls faced; byes aren't charged to the bowler; run outs aren't bowler wickets | Rules encoded once in `batting_innings` / `bowling_innings` views + a glossary layer in the prompt |
| **Off-by-one phases**: overs are 0-based in the raw data | 1-based `over_number` and a precomputed `phase` column (powerplay / middle / death) |
| **Renamed teams**: RCB was "Bangalore" until 2023, "Bengaluru" since | `teams.franchise`; the linker returns every historical name |
| **Silent wrong answers** | Tool loop with execution feedback: errors and empty results go back to the model to repair |
| **Untrusted SQL** | Read-only connection + `query_only`, single SELECT, keyword blocklist, 8 s timeout, row cap |

The final answer is a **typed object** (answer, exact SQL, chart spec, scope assumptions) validated with
Pydantic; the UI draws the chart from it and the benchmark re-executes the exact SQL.

## Benchmark

50 held-out questions with hand-written, executed gold SQL (10 easy / 24 medium / 16 hard, across 13
categories: nicknames, phases, franchise renames, women's cricket, head-to-head, minimum-sample rankings,
multi-step). Metric: **execution accuracy** (Spider/BIRD-style). Few-shot examples come from a separate
20-question bank; disjointness is asserted in code.

### Results

| Model | Setup | n | Exec. accuracy | Easy | Medium | Hard |
|---|---|---|---|---|---|---|
| gpt-oss-120b (Groq) | full system | 50 | **94%** (47/50) | 100% | 96% | 88% |
| gemini-3.5-flash-lite | full system | 43* | **91%** | 100% | 89% | 86% |
| gemini-3.5-flash-lite | − entity linking | 43* | 91% | 100% | 95% | 79% |
| gemini-3.5-flash-lite | − glossary | 43* | 86% | 100% | 95% | 64% |
| gemini-3.5-flash-lite | baseline (schema only) | 43* | 81% | 90% | 95% | 57% |

\* Ablations ran on Gemini's free tier. Every variant is scored on the **same** 43 questions:
the questions that all variants completed. Records lost to provider outages were dropped, not
counted as wrong. Full tables with bootstrap CIs are in [bench/RESULTS.md](bench/RESULTS.md).
Charts are in `bench/results/*/accuracy.png`.

**What the ablations say.** On easy and medium questions the extra context barely matters. On
hard questions it decides the result: schema-only gets 57%, and the full system gets 86%.
- The glossary (cricket scoring rules, phases, franchise renames) is the largest single
  contributor.
- Entity linking adds nothing overall. It still helps on hard questions (79% → 86%), where
  names are ambiguous ("Rashid Khan" is two players).
- With n = 43, the confidence intervals overlap. Read these results as directional, not
  significant.
- The few-shot and self-repair ablations are pending; the free-tier quota ran out.

**Error analysis (gpt-oss-120b, the 3 misses):**
- t29 summed `runs_batter` where the question meant team runs (`runs_total`, which includes
  extras).
- t43 assumed `team2` always bats second. The toss decides who bats first, so the query has to
  read the innings order.
- t48 returned raw counts when the question asked for a percentage.

All three produce valid SQL with the wrong semantics, which is the hard part of text-to-SQL. The
first two are glossary gaps and can be fixed with one rule each.

**Gold-set honesty.** Writing the benchmark found one bug in the gold SQL itself: t47 counted
no-result matches. It was corrected before the final runs. Cricsheet has no Afghanistan
domestic data, so a question about it was replaced instead of marked as unanswerable.

```bash
python bench/build_gold.py            # validate gold SQL, write test/example sets
python bench/run.py --variant all     # run every ablation (resumable)
python bench/report.py                # leaderboard + chart -> bench/RESULTS.md
```

## Architecture

```
Cricsheet JSON (IPL, T20I, ODI) ──► ingest.py ──► SQLite star schema
                                                  deliveries (fact, 3.35M) · matches · players · teams · match_players
                                                  views: batting_innings · bowling_innings
question ──► retrieve 3 similar solved examples (BGE embeddings)
         ──► LLM tool loop:  find_entity → run_sql (sandboxed) → [repair] → final_answer (typed)
         ──► FastAPI ──► scorecard-style UI (answer · chart · table · query)
```

## Run locally

```bash
python -m venv .venv && .venv/Scripts/activate
pip install -r requirements.txt
echo GROQ_API_KEY=gsk_... > .env          # free key: console.groq.com
python -m howzat.ingest                   # download Cricsheet + build data/howzat.db (~2 min)
uvicorn howzat.api:app --port 7860
pytest -q
```

## Limitations

* Cricsheet does not publish matches involving **Afghanistan**, so e.g. Rashid Khan's international
  record is missing (his IPL record is complete).
* Test matches are not included (the ball-by-ball schema is built for limited-overs cricket).
* The benchmark is 50 questions: read the bootstrap CIs before comparing close variants.
