"""The semantic layer: compact schema + cricket glossary the model sees.

Text-to-SQL fails most often on *domain semantics*, not syntax: e.g. counting wides as balls
faced, charging byes to the bowler, or 0- vs 1-based overs. These definitions are written once
here and mirrored in the batting_innings / bowling_innings views.
"""

SCHEMA = """
TABLES (SQLite):
players(player_id, name, surname)          -- name as printed, e.g. 'V Kohli', 'JJ Bumrah'
teams(name, franchise, short_name, team_type)  -- franchise groups renamed IPL sides (e.g. Delhi Daredevils -> Delhi Capitals)
matches(match_id, competition, gender, season, start_date, year, city, venue, team1, team2,
        toss_winner, toss_decision, winner, result, win_by_runs, win_by_wickets, method,
        stage, player_of_match)
   competition IN ('IPL','T20I','ODI'); gender IN ('male','female'); result IN ('win','tie','no result','draw')
   season = IPL season year as text, e.g. '2024'; start_date ISO 'YYYY-MM-DD'; stage e.g. 'Final'
match_players(match_id, team, player_id)   -- playing XI membership
deliveries(match_id, innings, is_super_over, batting_team, bowling_team, over_number, ball_in_over,
           phase, batter_id, bowler_id, non_striker_id, runs_batter, runs_extras, runs_total,
           wides, noballs, byes, legbyes, is_legal_ball, is_four, is_six, is_dot, is_wicket,
           wicket_kind, player_out_id, bowler_wicket, fielder_id)
   over_number is 1-based. phase IN ('powerplay','middle','death').
VIEWS (prefer these for player stats; they already exclude super overs):
batting_innings(match_id, innings, player_id, team, opposition, runs, balls_faced, fours, sixes,
                dots_faced, dismissed, how_out)
bowling_innings(match_id, innings, player_id, team, opposition, legal_balls, runs_conceded,
                wickets, dots, wides, noballs)
"""

GLOSSARY = """
CRICKET DEFINITIONS (use exactly):
- Default scope: if the user does not name a competition, say which one you assumed. Men's
  cricket unless 'women' is mentioned (filter matches.gender).
- Balls faced exclude wides. Strike rate = 100.0 * SUM(runs) / SUM(balls_faced).
- Batting average = SUM(runs) / NULLIF(SUM(dismissed), 0).
- Runs conceded by a bowler = runs_batter + wides + noballs (byes/leg-byes are NOT charged).
- Economy = 6.0 * SUM(runs_conceded) / SUM(legal_balls). Overs bowled = legal_balls / 6.
- Bowling average = SUM(runs_conceded) / NULLIF(SUM(wickets), 0); bowling strike rate = SUM(legal_balls)/NULLIF(SUM(wickets),0).
- Bowler wickets exclude run outs (use bowler_wicket=1 or bowling_innings.wickets).
- Phases (T20/IPL): powerplay = overs 1-6, middle = 7-15, death = 16-20. ODI: 1-10, 11-40, 41-50.
  Use deliveries.phase for phase questions (and is_super_over = 0).
- Boundary = four or six. Dot ball % = 100.0 * dots / balls.
- Fifty = innings with 50-99 runs; hundred/century = innings with >= 100 runs.
- A 'season' in IPL = matches.season (the calendar year, e.g. '2024'). 'Last N seasons' counts
  back from the latest season in the data.
- Exclude super overs (is_super_over = 0) unless the question is about super overs.
- Team names: use matches.team1/team2/winner and deliveries.batting_team/bowling_team text values;
  for IPL franchise history join teams ON teams.name = <team column> and filter teams.franchise.
- Player name columns hold short names ('V Kohli'): ALWAYS resolve people with find_entity first,
  then filter by player_id.
- Use minimum-sample filters for rate stats when ranking (e.g. balls_faced >= 100 or legal_balls >= 120) and say so.
"""
