---
title: Howzat
emoji: 🏏
colorFrom: green
colorTo: yellow
sdk: docker
app_port: 7860
pinned: false
short_description: Ask cricket questions; an LLM agent writes and runs the SQL
---

# Howzat

**Ask cricket questions in plain English. An LLM agent resolves the players, writes SQL over 3.35 million
ball-by-ball deliveries, checks its own result, and shows the query behind every answer.**

<!-- LIVE_LINK -->

> *"Bumrah's economy in IPL death overs since 2022"* · *"How many times has Rashid Khan dismissed Virat
> Kohli?"* · *"Smriti Mandhana's runs by year in women's T20Is"*

Data: every IPL, T20I and ODI match on [Cricsheet](https://cricsheet.org) (men's and women's):
**10,396 matches, 3,347,728 deliveries, 9,683 players**, rebuilt daily.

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

<!-- RESULTS -->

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
