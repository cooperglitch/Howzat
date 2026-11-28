-- Howzat warehouse: a star schema over Cricsheet ball-by-ball data.
-- Fact table: deliveries (one row per ball bowled). Dimensions: matches, players, teams.
-- The v_batting_innings / v_bowling_innings views encode cricket's scoring rules ONCE, so
-- neither the LLM nor a human analyst re-derives "balls faced" or "runs conceded" per query.
-- ingest.py materialises them into indexed tables batting_innings / bowling_innings: the views
-- re-aggregate 3.35M rows per query (4-7 s locally, timeouts on a 0.1-CPU host), while the
-- tables answer in milliseconds and only change when new matches are loaded.

CREATE TABLE IF NOT EXISTS players (
    player_id   TEXT PRIMARY KEY,     -- Cricsheet registry id (stable across matches)
    name        TEXT NOT NULL,        -- as printed by Cricsheet, e.g. 'V Kohli'
    surname     TEXT NOT NULL         -- lower-cased last token, used for entity linking
);

CREATE TABLE IF NOT EXISTS teams (
    name        TEXT PRIMARY KEY,     -- as it appears in the data
    franchise   TEXT NOT NULL,        -- renamed IPL sides share a franchise
    short_name  TEXT,
    team_type   TEXT                  -- 'club' | 'international'
);

CREATE TABLE IF NOT EXISTS matches (
    match_id        INTEGER PRIMARY KEY,
    competition     TEXT NOT NULL,    -- 'IPL' | 'T20I' | 'ODI'
    gender          TEXT NOT NULL,    -- 'male' | 'female'
    season          TEXT,             -- IPL season year, e.g. '2024'
    start_date      TEXT NOT NULL,    -- ISO date
    year            INTEGER NOT NULL,
    city            TEXT,
    venue           TEXT,             -- normalised venue name
    team1           TEXT NOT NULL,
    team2           TEXT NOT NULL,
    toss_winner     TEXT,
    toss_decision   TEXT,             -- 'bat' | 'field'
    winner          TEXT,             -- NULL for no result / tie (see result)
    result          TEXT NOT NULL,    -- 'win' | 'tie' | 'no result' | 'draw'
    win_by_runs     INTEGER,
    win_by_wickets  INTEGER,
    method          TEXT,             -- e.g. 'D/L'
    stage           TEXT,             -- e.g. 'Final', 'Qualifier 1'
    player_of_match TEXT              -- player name
);

CREATE TABLE IF NOT EXISTS match_players (
    match_id   INTEGER NOT NULL REFERENCES matches(match_id),
    team       TEXT NOT NULL,
    player_id  TEXT NOT NULL REFERENCES players(player_id),
    PRIMARY KEY (match_id, player_id)
);

CREATE TABLE IF NOT EXISTS deliveries (
    match_id        INTEGER NOT NULL REFERENCES matches(match_id),
    innings         INTEGER NOT NULL,    -- 1, 2 (3, 4 = super overs)
    is_super_over   INTEGER NOT NULL,
    batting_team    TEXT NOT NULL,
    bowling_team    TEXT NOT NULL,
    over_number     INTEGER NOT NULL,    -- 1-based: over 1 = first over
    ball_in_over    INTEGER NOT NULL,    -- sequence of the delivery within the over (incl. extras)
    phase           TEXT NOT NULL,       -- T20: powerplay 1-6, middle 7-15, death 16-20; ODI: 1-10, 11-40, 41-50
    batter_id       TEXT NOT NULL,
    bowler_id       TEXT NOT NULL,
    non_striker_id  TEXT NOT NULL,
    runs_batter     INTEGER NOT NULL,    -- runs off the bat
    runs_extras     INTEGER NOT NULL,
    runs_total      INTEGER NOT NULL,
    wides           INTEGER NOT NULL,
    noballs         INTEGER NOT NULL,
    byes            INTEGER NOT NULL,
    legbyes         INTEGER NOT NULL,
    is_legal_ball   INTEGER NOT NULL,    -- 0 for wides and no-balls
    is_four         INTEGER NOT NULL,
    is_six          INTEGER NOT NULL,
    is_dot          INTEGER NOT NULL,    -- legal ball, zero runs_total
    is_wicket       INTEGER NOT NULL,
    wicket_kind     TEXT,                -- caught, bowled, lbw, run out, stumped, ...
    player_out_id   TEXT,
    bowler_wicket   INTEGER NOT NULL,    -- 1 if the dismissal is credited to the bowler
    fielder_id      TEXT
);
CREATE INDEX IF NOT EXISTS ix_del_match  ON deliveries (match_id, innings);
CREATE INDEX IF NOT EXISTS ix_del_batter ON deliveries (batter_id);
CREATE INDEX IF NOT EXISTS ix_del_bowler ON deliveries (bowler_id);
CREATE INDEX IF NOT EXISTS ix_matches_comp ON matches (competition, gender, year);

-- One row per batter per innings. balls_faced excludes wides (a wide is not a ball faced).
-- dismissed also catches run-outs at the non-striker's end; 'retired hurt' is not a dismissal.
CREATE VIEW IF NOT EXISTS v_batting_innings AS
WITH bat AS (
    SELECT d.match_id, d.innings, d.batter_id AS player_id, d.batting_team AS team,
           d.bowling_team AS opposition,
           SUM(d.runs_batter)                           AS runs,
           SUM(CASE WHEN d.wides = 0 THEN 1 ELSE 0 END) AS balls_faced,
           SUM(d.is_four)                               AS fours,
           SUM(d.is_six)                                AS sixes,
           SUM(CASE WHEN d.wides = 0 AND d.runs_batter = 0 THEN 1 ELSE 0 END) AS dots_faced
    FROM deliveries d
    WHERE d.is_super_over = 0
    GROUP BY d.match_id, d.innings, d.batter_id
), outs AS (
    SELECT match_id, innings, player_out_id AS player_id, MAX(wicket_kind) AS how_out
    FROM deliveries
    WHERE is_super_over = 0 AND player_out_id IS NOT NULL
      AND wicket_kind NOT IN ('retired hurt', 'retired not out')
    GROUP BY match_id, innings, player_out_id
)
SELECT bat.*, CASE WHEN outs.player_id IS NULL THEN 0 ELSE 1 END AS dismissed, outs.how_out
FROM bat LEFT JOIN outs
  ON outs.match_id = bat.match_id AND outs.innings = bat.innings AND outs.player_id = bat.player_id;

-- One row per bowler per innings. runs_conceded excludes byes and leg-byes (not charged to
-- the bowler); wickets exclude run outs etc. (bowler_wicket flag).
CREATE VIEW IF NOT EXISTS v_bowling_innings AS
SELECT d.match_id, d.innings, d.bowler_id AS player_id, d.bowling_team AS team,
       d.batting_team AS opposition,
       SUM(d.is_legal_ball)                                   AS legal_balls,
       SUM(d.runs_batter + d.wides + d.noballs)               AS runs_conceded,
       SUM(d.bowler_wicket)                                   AS wickets,
       SUM(d.is_dot)                                          AS dots,
       SUM(d.wides)                                           AS wides,
       SUM(d.noballs)                                         AS noballs
FROM deliveries d
WHERE d.is_super_over = 0
GROUP BY d.match_id, d.innings, d.bowler_id;
