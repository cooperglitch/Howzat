"""Author the benchmark: question + gold SQL pairs, validated by executing every gold query.

Two disjoint files are written:
  bench/test.jsonl      held-out evaluation questions (never shown to the agent)
  bench/examples.jsonl  solved examples the agent may retrieve as few-shot context

Categories follow the failure modes of text-to-SQL on domain data: entity resolution,
domain metrics (strike rate / economy definitions), phases, franchise renames, gender
scoping, time windows, ranking with minimum samples, and multi-step reasoning.

    python bench/build_gold.py
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "howzat.db"

IPL = "m.competition = 'IPL'"
# Names are NOT unique in Cricsheet (e.g. two different 'Rashid Khan's). Gold SQL pins the
# player with the most matches, which is the famous one for every name used here.
P = lambda n: (f"(SELECT p.player_id FROM players p WHERE p.name = '{n}' ORDER BY "  # noqa: E731
               f"(SELECT COUNT(*) FROM match_players x WHERE x.player_id = p.player_id) DESC LIMIT 1)")

TEST = [
    # ---------------- easy: single-table / single-entity lookups
    ("t01", "easy", "lookup", "How many IPL matches has MS Dhoni played?",
     f"SELECT COUNT(*) FROM match_players mp JOIN matches m ON m.match_id = mp.match_id "
     f"WHERE mp.player_id = {P('MS Dhoni')} AND {IPL}", False),
    ("t02", "easy", "lookup", "Which team won the IPL final in 2016?",
     f"SELECT winner FROM matches m WHERE {IPL} AND season = '2016' AND stage = 'Final'", False),
    ("t03", "easy", "aggregate", "How many matches were played in IPL 2023?",
     f"SELECT COUNT(*) FROM matches m WHERE {IPL} AND season = '2023'", False),
    ("t04", "easy", "aggregate", "How many IPL titles have Mumbai Indians won?",
     f"SELECT COUNT(*) FROM matches m WHERE {IPL} AND stage = 'Final' AND winner = 'Mumbai Indians'", False),
    ("t05", "easy", "player_batting", "How many runs has Virat Kohli scored in the IPL?",
     f"SELECT SUM(b.runs) FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     f"WHERE b.player_id = {P('V Kohli')} AND {IPL}", False),
    ("t06", "easy", "player_bowling", "How many IPL wickets has Yuzvendra Chahal taken?",
     f"SELECT SUM(w.wickets) FROM bowling_innings w JOIN matches m ON m.match_id = w.match_id "
     f"WHERE w.player_id = {P('YS Chahal')} AND {IPL}", False),
    ("t07", "easy", "player_batting", "How many sixes has Chris Gayle hit in the IPL?",
     f"SELECT SUM(b.sixes) FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     f"WHERE b.player_id = {P('CH Gayle')} AND {IPL}", False),
    ("t08", "easy", "lookup", "Who was player of the match in the 2024 IPL final?",
     f"SELECT player_of_match FROM matches m WHERE {IPL} AND season = '2024' AND stage = 'Final'", False),
    ("t09", "easy", "aggregate", "How many men's ODIs did India play in 2023?",
     "SELECT COUNT(*) FROM matches WHERE competition = 'ODI' AND gender = 'male' AND year = 2023 "
     "AND (team1 = 'India' OR team2 = 'India')", False),
    ("t10", "easy", "venue", "How many IPL matches have been played at Wankhede Stadium?",
     f"SELECT COUNT(*) FROM matches m WHERE {IPL} AND venue = 'Wankhede Stadium'", False),

    # ---------------- medium: domain metrics, rankings, phases
    ("t11", "medium", "metric", "What is Virat Kohli's strike rate in the IPL?",
     f"SELECT ROUND(100.0 * SUM(b.runs) / SUM(b.balls_faced), 2) FROM batting_innings b "
     f"JOIN matches m ON m.match_id = b.match_id WHERE b.player_id = {P('V Kohli')} AND {IPL}", False),
    ("t12", "medium", "metric", "What is Jasprit Bumrah's economy rate in IPL death overs?",
     f"SELECT ROUND(6.0 * SUM(d.runs_batter + d.wides + d.noballs) / SUM(d.is_legal_ball), 2) "
     f"FROM deliveries d JOIN matches m ON m.match_id = d.match_id WHERE d.bowler_id = {P('JJ Bumrah')} "
     f"AND {IPL} AND d.phase = 'death' AND d.is_super_over = 0", False),
    ("t13", "medium", "ranking", "Who are the top 5 run-scorers in IPL history?",
     f"SELECT p.name, SUM(b.runs) AS runs FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     f"JOIN players p ON p.player_id = b.player_id WHERE {IPL} GROUP BY b.player_id ORDER BY runs DESC LIMIT 5", True),
    ("t14", "medium", "ranking", "Who are the top 5 wicket-takers in IPL history?",
     f"SELECT p.name, SUM(w.wickets) AS wkts FROM bowling_innings w JOIN matches m ON m.match_id = w.match_id "
     f"JOIN players p ON p.player_id = w.player_id WHERE {IPL} GROUP BY w.player_id ORDER BY wkts DESC LIMIT 5", True),
    ("t15", "medium", "metric", "What is MS Dhoni's batting average in the IPL?",
     f"SELECT ROUND(1.0 * SUM(b.runs) / NULLIF(SUM(b.dismissed), 0), 2) FROM batting_innings b "
     f"JOIN matches m ON m.match_id = b.match_id WHERE b.player_id = {P('MS Dhoni')} AND {IPL}", False),
    ("t16", "medium", "ranking", "Which batter scored the most runs in IPL 2024?",
     f"SELECT p.name, SUM(b.runs) AS runs FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     f"JOIN players p ON p.player_id = b.player_id WHERE {IPL} AND m.season = '2024' "
     f"GROUP BY b.player_id ORDER BY runs DESC LIMIT 1", False),
    ("t17", "medium", "phase", "How many runs has Suryakumar Yadav scored in the death overs of the IPL?",
     f"SELECT SUM(d.runs_batter) FROM deliveries d JOIN matches m ON m.match_id = d.match_id "
     f"WHERE d.batter_id = {P('SA Yadav')} AND {IPL} AND d.phase = 'death' AND d.is_super_over = 0", False),
    # (Cricsheet has no matches involving Afghanistan, so no Rashid Khan T20I question.)
    ("t18", "medium", "metric", "What is Kuldeep Yadav's economy rate in men's T20 internationals?",
     f"SELECT ROUND(6.0 * SUM(w.runs_conceded) / SUM(w.legal_balls), 2) FROM bowling_innings w "
     f"JOIN matches m ON m.match_id = w.match_id WHERE w.player_id = {P('Kuldeep Yadav')} "
     f"AND m.competition = 'T20I' AND m.gender = 'male'", False),
    ("t19", "medium", "aggregate", "How many centuries has Virat Kohli scored in ODIs?",
     f"SELECT COUNT(*) FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     f"WHERE b.player_id = {P('V Kohli')} AND m.competition = 'ODI' AND b.runs >= 100", False),
    ("t20", "medium", "team", "How many IPL matches have Chennai Super Kings won?",
     f"SELECT COUNT(*) FROM matches m WHERE {IPL} AND winner = 'Chennai Super Kings'", False),
    ("t21", "medium", "franchise", "How many IPL matches have Royal Challengers won across all seasons, including as Bangalore?",
     f"SELECT COUNT(*) FROM matches m WHERE {IPL} AND winner IN "
     f"('Royal Challengers Bangalore', 'Royal Challengers Bengaluru')", False),
    ("t22", "medium", "franchise", "How many IPL matches has the Delhi franchise won, counting the Daredevils years?",
     f"SELECT COUNT(*) FROM matches m WHERE {IPL} AND winner IN ('Delhi Daredevils', 'Delhi Capitals')", False),
    ("t23", "medium", "women", "Who has scored the most runs in women's T20 internationals?",
     "SELECT p.name, SUM(b.runs) AS runs FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     "JOIN players p ON p.player_id = b.player_id WHERE m.competition = 'T20I' AND m.gender = 'female' "
     "GROUP BY b.player_id ORDER BY runs DESC LIMIT 1", False),
    ("t24", "medium", "women", "How many runs has Smriti Mandhana scored in women's ODIs?",
     f"SELECT SUM(b.runs) FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     f"WHERE b.player_id = {P('S Mandhana')} AND m.competition = 'ODI' AND m.gender = 'female'", False),
    ("t25", "medium", "toss", "In IPL matches, what percentage of toss winners chose to field first?",
     f"SELECT ROUND(100.0 * SUM(toss_decision = 'field') / COUNT(*), 2) FROM matches m "
     f"WHERE {IPL} AND toss_decision IS NOT NULL", False),
    ("t26", "medium", "venue", "What is the average first-innings total at M Chinnaswamy Stadium in the IPL?",
     f"SELECT ROUND(AVG(t), 2) FROM (SELECT d.match_id, SUM(d.runs_total) AS t FROM deliveries d "
     f"JOIN matches m ON m.match_id = d.match_id WHERE {IPL} AND m.venue = 'M Chinnaswamy Stadium' "
     f"AND d.innings = 1 GROUP BY d.match_id)", False),
    ("t27", "medium", "nickname", "How many IPL runs has Hitman scored?",
     f"SELECT SUM(b.runs) FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     f"WHERE b.player_id = {P('RG Sharma')} AND {IPL}", False),
    ("t28", "medium", "nickname", "How many wickets has Jaddu taken in the IPL?",
     f"SELECT SUM(w.wickets) FROM bowling_innings w JOIN matches m ON m.match_id = w.match_id "
     f"WHERE w.player_id = {P('RA Jadeja')} AND {IPL}", False),
    ("t29", "medium", "phase", "Which team has scored the most runs in IPL powerplays?",
     f"SELECT d.batting_team, SUM(d.runs_total) AS runs FROM deliveries d JOIN matches m ON m.match_id = d.match_id "
     f"WHERE {IPL} AND d.phase = 'powerplay' AND d.is_super_over = 0 GROUP BY d.batting_team "
     f"ORDER BY runs DESC LIMIT 1", False),
    ("t30", "medium", "player_bowling", "How many dot balls has Bhuvneshwar Kumar bowled in the IPL?",
     f"SELECT SUM(w.dots) FROM bowling_innings w JOIN matches m ON m.match_id = w.match_id "
     f"WHERE w.player_id = {P('B Kumar')} AND {IPL}", False),
    ("t31", "medium", "time", "How many runs did Shubman Gill score in IPL 2023?",
     f"SELECT SUM(b.runs) FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     f"WHERE b.player_id = {P('Shubman Gill')} AND {IPL} AND m.season = '2023'", False),
    ("t32", "medium", "h2h", "How many times has India beaten Australia in men's ODIs?",
     "SELECT COUNT(*) FROM matches WHERE competition = 'ODI' AND gender = 'male' AND winner = 'India' "
     "AND ((team1 = 'India' AND team2 = 'Australia') OR (team1 = 'Australia' AND team2 = 'India'))", False),
    ("t33", "medium", "dismissal", "How many times has Virat Kohli been dismissed caught in the IPL?",
     f"SELECT COUNT(*) FROM deliveries d JOIN matches m ON m.match_id = d.match_id "
     f"WHERE d.player_out_id = {P('V Kohli')} AND d.wicket_kind = 'caught' AND {IPL} AND d.is_super_over = 0", False),
    ("t34", "medium", "fielding", "Which fielder has taken the most catches in IPL history?",
     f"SELECT p.name, COUNT(*) AS catches FROM deliveries d JOIN matches m ON m.match_id = d.match_id "
     f"JOIN players p ON p.player_id = d.fielder_id WHERE {IPL} AND d.wicket_kind = 'caught' "
     f"AND d.is_super_over = 0 GROUP BY d.fielder_id ORDER BY catches DESC LIMIT 1", False),

    # ---------------- hard: minimum samples, multi-step, head-to-head ball level
    ("t35", "hard", "ranking", "Among batters with at least 500 balls faced in IPL death overs, who has the highest strike rate?",
     f"SELECT p.name, ROUND(100.0 * SUM(d.runs_batter) / SUM(CASE WHEN d.wides = 0 THEN 1 ELSE 0 END), 2) AS sr "
     f"FROM deliveries d JOIN matches m ON m.match_id = d.match_id JOIN players p ON p.player_id = d.batter_id "
     f"WHERE {IPL} AND d.phase = 'death' AND d.is_super_over = 0 GROUP BY d.batter_id "
     f"HAVING SUM(CASE WHEN d.wides = 0 THEN 1 ELSE 0 END) >= 500 ORDER BY sr DESC LIMIT 1", False),
    ("t36", "hard", "ranking", "Which bowler has the best economy in IPL powerplays, minimum 600 legal balls?",
     f"SELECT p.name, ROUND(6.0 * SUM(d.runs_batter + d.wides + d.noballs) / SUM(d.is_legal_ball), 2) AS econ "
     f"FROM deliveries d JOIN matches m ON m.match_id = d.match_id JOIN players p ON p.player_id = d.bowler_id "
     f"WHERE {IPL} AND d.phase = 'powerplay' AND d.is_super_over = 0 GROUP BY d.bowler_id "
     f"HAVING SUM(d.is_legal_ball) >= 600 ORDER BY econ ASC LIMIT 1", False),
    ("t37", "hard", "h2h", "How many times has Jasprit Bumrah dismissed Virat Kohli across all competitions?",
     f"SELECT COUNT(*) FROM deliveries d WHERE d.bowler_id = {P('JJ Bumrah')} AND d.player_out_id = {P('V Kohli')} "
     f"AND d.bowler_wicket = 1 AND d.is_super_over = 0", False),
    ("t38", "hard", "h2h", "How many runs has Virat Kohli scored off Jasprit Bumrah's bowling in the IPL?",
     f"SELECT SUM(d.runs_batter) FROM deliveries d JOIN matches m ON m.match_id = d.match_id "
     f"WHERE d.batter_id = {P('V Kohli')} AND d.bowler_id = {P('JJ Bumrah')} AND {IPL} AND d.is_super_over = 0", False),
    ("t39", "hard", "time", "Year by year, how many IPL runs did Virat Kohli score from 2020 to 2024?",
     f"SELECT m.season, SUM(b.runs) AS runs FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     f"WHERE b.player_id = {P('V Kohli')} AND {IPL} AND m.season BETWEEN '2020' AND '2024' "
     f"GROUP BY m.season ORDER BY m.season", True),
    ("t40", "hard", "multi_step", "Which IPL season had the highest average runs per match?",
     f"SELECT m.season, ROUND(1.0 * SUM(d.runs_total) / COUNT(DISTINCT d.match_id), 2) AS rpm "
     f"FROM deliveries d JOIN matches m ON m.match_id = d.match_id WHERE {IPL} AND d.is_super_over = 0 "
     f"GROUP BY m.season ORDER BY rpm DESC LIMIT 1", False),
    ("t41", "hard", "multi_step", "What is the highest team total in a single IPL innings, and which team made it?",
     f"SELECT d.batting_team, SUM(d.runs_total) AS total FROM deliveries d JOIN matches m ON m.match_id = d.match_id "
     f"WHERE {IPL} AND d.is_super_over = 0 GROUP BY d.match_id, d.innings ORDER BY total DESC LIMIT 1", False),
    ("t42", "hard", "multi_step", "What is the highest individual score in IPL history and who made it?",
     f"SELECT p.name, b.runs FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     f"JOIN players p ON p.player_id = b.player_id WHERE {IPL} ORDER BY b.runs DESC LIMIT 1", False),
    ("t43", "hard", "multi_step", "How many IPL matches were won by the team batting second?",
     f"SELECT COUNT(*) FROM matches m WHERE {IPL} AND result = 'win' AND win_by_wickets IS NOT NULL", False),
    ("t44", "hard", "ranking", "Who has the most fifties (50-99) in IPL history?",
     f"SELECT p.name, COUNT(*) AS fifties FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     f"JOIN players p ON p.player_id = b.player_id WHERE {IPL} AND b.runs BETWEEN 50 AND 99 "
     f"GROUP BY b.player_id ORDER BY fifties DESC LIMIT 1", False),
    ("t45", "hard", "metric", "What is Rashid Khan's bowling strike rate in the IPL (balls per wicket)?",
     f"SELECT ROUND(1.0 * SUM(w.legal_balls) / NULLIF(SUM(w.wickets), 0), 2) FROM bowling_innings w "
     f"JOIN matches m ON m.match_id = w.match_id WHERE w.player_id = {P('Rashid Khan')} AND {IPL}", False),
    ("t46", "hard", "venue", "At which venue has Virat Kohli scored the most IPL runs?",
     f"SELECT m.venue, SUM(b.runs) AS runs FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     f"WHERE b.player_id = {P('V Kohli')} AND {IPL} GROUP BY m.venue ORDER BY runs DESC LIMIT 1", False),
    # Corrected after review: win % conventionally excludes no-result matches (the first
    # version counted them as non-wins). Documented in README.
    ("t47", "hard", "team", "Which team has the best win percentage in men's T20Is, minimum 50 matches?",
     "WITH t AS (SELECT team1 AS team, winner FROM matches WHERE competition = 'T20I' AND gender = 'male' "
     "AND result != 'no result' "
     "UNION ALL SELECT team2, winner FROM matches WHERE competition = 'T20I' AND gender = 'male' "
     "AND result != 'no result') "
     "SELECT team, ROUND(100.0 * SUM(winner = team) / COUNT(*), 2) AS win_pct FROM t GROUP BY team "
     "HAVING COUNT(*) >= 50 ORDER BY win_pct DESC LIMIT 1", False),
    ("t48", "hard", "phase", "What percentage of MS Dhoni's IPL runs came in the death overs?",
     f"SELECT ROUND(100.0 * SUM(CASE WHEN d.phase = 'death' THEN d.runs_batter ELSE 0 END) / SUM(d.runs_batter), 2) "
     f"FROM deliveries d JOIN matches m ON m.match_id = d.match_id WHERE d.batter_id = {P('MS Dhoni')} "
     f"AND {IPL} AND d.is_super_over = 0", False),
    ("t49", "hard", "toss", "In IPL matches, what percentage of toss winners went on to win the match?",
     f"SELECT ROUND(100.0 * SUM(winner = toss_winner) / COUNT(*), 2) FROM matches m "
     f"WHERE {IPL} AND result = 'win'", False),
    ("t50", "hard", "ranking", "Which bowler has dismissed MS Dhoni the most times in the IPL?",
     f"SELECT p.name, COUNT(*) AS n FROM deliveries d JOIN matches m ON m.match_id = d.match_id "
     f"JOIN players p ON p.player_id = d.bowler_id WHERE d.player_out_id = {P('MS Dhoni')} AND d.bowler_wicket = 1 "
     f"AND {IPL} AND d.is_super_over = 0 GROUP BY d.bowler_id ORDER BY n DESC LIMIT 1", False),
]

EXAMPLES = [
    ("e01", "How many IPL matches has Rohit Sharma played?",
     f"SELECT COUNT(*) FROM match_players mp JOIN matches m ON m.match_id = mp.match_id "
     f"WHERE mp.player_id = {P('RG Sharma')} AND {IPL}"),
    ("e02", "Which team won the IPL final in 2019?",
     f"SELECT winner FROM matches m WHERE {IPL} AND season = '2019' AND stage = 'Final'"),
    ("e03", "How many runs has AB de Villiers scored in the IPL?",
     f"SELECT SUM(b.runs) FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     f"WHERE b.player_id = {P('AB de Villiers')} AND {IPL}"),
    ("e04", "What is Andre Russell's IPL strike rate?",
     f"SELECT ROUND(100.0 * SUM(b.runs) / SUM(b.balls_faced), 2) FROM batting_innings b "
     f"JOIN matches m ON m.match_id = b.match_id WHERE b.player_id = {P('AD Russell')} AND {IPL}"),
    ("e05", "What is Sunil Narine's economy rate in IPL middle overs?",
     f"SELECT ROUND(6.0 * SUM(d.runs_batter + d.wides + d.noballs) / SUM(d.is_legal_ball), 2) "
     f"FROM deliveries d JOIN matches m ON m.match_id = d.match_id WHERE d.bowler_id = {P('SP Narine')} "
     f"AND {IPL} AND d.phase = 'middle' AND d.is_super_over = 0"),
    ("e06", "Top 3 six-hitters in IPL 2023",
     f"SELECT p.name, SUM(b.sixes) AS sixes FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     f"JOIN players p ON p.player_id = b.player_id WHERE {IPL} AND m.season = '2023' "
     f"GROUP BY b.player_id ORDER BY sixes DESC LIMIT 3"),
    ("e07", "How many IPL matches have Kolkata Knight Riders won at Eden Gardens?",
     f"SELECT COUNT(*) FROM matches m WHERE {IPL} AND winner = 'Kolkata Knight Riders' AND venue = 'Eden Gardens'"),
    ("e08", "How many IPL matches did Punjab win across Kings XI Punjab and Punjab Kings years?",
     f"SELECT COUNT(*) FROM matches m WHERE {IPL} AND winner IN ('Kings XI Punjab', 'Punjab Kings')"),
    ("e09", "Batting average of Babar Azam in men's T20Is",
     f"SELECT ROUND(1.0 * SUM(b.runs) / NULLIF(SUM(b.dismissed), 0), 2) FROM batting_innings b "
     f"JOIN matches m ON m.match_id = b.match_id WHERE b.player_id = {P('Babar Azam')} "
     f"AND m.competition = 'T20I' AND m.gender = 'male'"),
    ("e10", "Most wickets in women's ODIs",
     "SELECT p.name, SUM(w.wickets) AS wkts FROM bowling_innings w JOIN matches m ON m.match_id = w.match_id "
     "JOIN players p ON p.player_id = w.player_id WHERE m.competition = 'ODI' AND m.gender = 'female' "
     "GROUP BY w.player_id ORDER BY wkts DESC LIMIT 1"),
    ("e11", "Runs scored by KL Rahul in the IPL powerplay",
     f"SELECT SUM(d.runs_batter) FROM deliveries d JOIN matches m ON m.match_id = d.match_id "
     f"WHERE d.batter_id = {P('KL Rahul')} AND {IPL} AND d.phase = 'powerplay' AND d.is_super_over = 0"),
    ("e12", "How many hundreds has Rohit Sharma made in ODIs?",
     f"SELECT COUNT(*) FROM batting_innings b JOIN matches m ON m.match_id = b.match_id "
     f"WHERE b.player_id = {P('RG Sharma')} AND m.competition = 'ODI' AND b.runs >= 100"),
    ("e13", "How many times has England beaten Australia in men's T20Is?",
     "SELECT COUNT(*) FROM matches WHERE competition = 'T20I' AND gender = 'male' AND winner = 'England' "
     "AND ((team1 = 'England' AND team2 = 'Australia') OR (team1 = 'Australia' AND team2 = 'England'))"),
    ("e14", "Highest strike rate in IPL powerplays, minimum 300 balls",
     f"SELECT p.name, ROUND(100.0 * SUM(d.runs_batter) / SUM(CASE WHEN d.wides = 0 THEN 1 ELSE 0 END), 2) AS sr "
     f"FROM deliveries d JOIN matches m ON m.match_id = d.match_id JOIN players p ON p.player_id = d.batter_id "
     f"WHERE {IPL} AND d.phase = 'powerplay' AND d.is_super_over = 0 GROUP BY d.batter_id "
     f"HAVING SUM(CASE WHEN d.wides = 0 THEN 1 ELSE 0 END) >= 300 ORDER BY sr DESC LIMIT 1"),
    ("e15", "Season by season wickets of Jasprit Bumrah in the IPL",
     f"SELECT m.season, SUM(w.wickets) AS wkts FROM bowling_innings w JOIN matches m ON m.match_id = w.match_id "
     f"WHERE w.player_id = {P('JJ Bumrah')} AND {IPL} GROUP BY m.season ORDER BY m.season"),
    ("e16", "How many times has Rashid Khan dismissed Virat Kohli?",
     f"SELECT COUNT(*) FROM deliveries d WHERE d.bowler_id = {P('Rashid Khan')} AND d.player_out_id = {P('V Kohli')} "
     f"AND d.bowler_wicket = 1 AND d.is_super_over = 0"),
    ("e17", "Lowest team total in a completed IPL innings",
     f"SELECT d.batting_team, SUM(d.runs_total) AS total FROM deliveries d JOIN matches m ON m.match_id = d.match_id "
     f"WHERE {IPL} AND d.is_super_over = 0 AND m.method IS NULL AND m.result = 'win' "
     f"GROUP BY d.match_id, d.innings ORDER BY total ASC LIMIT 1"),
    ("e18", "Percentage of AB de Villiers' IPL runs that came from boundaries",
     f"SELECT ROUND(100.0 * SUM(4 * b.fours + 6 * b.sixes) / SUM(b.runs), 2) FROM batting_innings b "
     f"JOIN matches m ON m.match_id = b.match_id WHERE b.player_id = {P('AB de Villiers')} AND {IPL}"),
    ("e19", "Which venue has hosted the most IPL finals?",
     f"SELECT venue, COUNT(*) AS n FROM matches m WHERE {IPL} AND stage = 'Final' GROUP BY venue ORDER BY n DESC LIMIT 1"),
    ("e20", "How many matches did Chennai Super Kings win in IPL 2023?",
     f"SELECT COUNT(*) FROM matches m WHERE {IPL} AND season = '2023' AND winner = 'Chennai Super Kings'"),
]


def main() -> None:
    con = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    ok = True
    out_t = []
    for qid, diff, cat, q, sql, ordered in TEST:
        rows = con.execute(sql).fetchall()
        if not rows or rows[0][0] is None:
            print("EMPTY", qid, q)
            ok = False
        print(f"{qid} [{diff:6}] {q[:70]:70} -> {rows[:3]}")
        out_t.append({"id": qid, "difficulty": diff, "category": cat, "question": q, "gold_sql": sql,
                      "order_matters": ordered})
    out_e = []
    for qid, q, sql in EXAMPLES:
        rows = con.execute(sql).fetchall()
        if not rows or rows[0][0] is None:
            print("EMPTY", qid, q)
            ok = False
        out_e.append({"id": qid, "question": q, "sql": sql})
    test_q = {t["question"].lower() for t in out_t}
    assert not any(e["question"].lower() in test_q for e in out_e), "example leaks into test set"
    (ROOT / "bench" / "test.jsonl").write_text("\n".join(json.dumps(t) for t in out_t) + "\n")
    (ROOT / "bench" / "examples.jsonl").write_text("\n".join(json.dumps(e) for e in out_e) + "\n")
    print(f"\n{len(out_t)} test questions, {len(out_e)} examples written. all non-empty: {ok}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
