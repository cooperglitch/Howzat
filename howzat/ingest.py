"""Download Cricsheet JSON archives and load them into the SQLite warehouse.

    python -m howzat.ingest            # download (if needed) + build data/howzat.db
"""
from __future__ import annotations

import io
import json
import logging
import re
import sqlite3
import urllib.request
import zipfile
from pathlib import Path

from .config import settings

log = logging.getLogger("howzat.ingest")
SOURCES = {"IPL": "ipl_json", "T20I": "t20s_json", "ODI": "odis_json"}
SCHEMA = (Path(__file__).parent / "schema.sql").read_text()

# Dismissals credited to the bowler (Laws of Cricket); run outs, obstructing etc. are not.
BOWLER_KINDS = {"bowled", "caught", "caught and bowled", "lbw", "stumped", "hit wicket"}

# Renamed IPL franchises: same team, new name.
FRANCHISE = {
    "Delhi Daredevils": "Delhi Capitals", "Kings XI Punjab": "Punjab Kings",
    "Deccan Chargers": "Sunrisers Hyderabad", "Royal Challengers Bangalore": "Royal Challengers Bengaluru",
    "Rising Pune Supergiants": "Rising Pune Supergiant",
}
SHORT = {
    "Chennai Super Kings": "CSK", "Mumbai Indians": "MI", "Royal Challengers Bengaluru": "RCB",
    "Royal Challengers Bangalore": "RCB", "Kolkata Knight Riders": "KKR",
    "Sunrisers Hyderabad": "SRH", "Delhi Capitals": "DC", "Delhi Daredevils": "DD",
    "Punjab Kings": "PBKS", "Kings XI Punjab": "KXIP", "Rajasthan Royals": "RR",
    "Lucknow Super Giants": "LSG", "Gujarat Titans": "GT", "Deccan Chargers": "DCG",
    "Gujarat Lions": "GL", "Rising Pune Supergiant": "RPS", "Rising Pune Supergiants": "RPS",
    "Pune Warriors": "PWI", "Kochi Tuskers Kerala": "KTK",
}


def normalise_venue(v: str | None) -> str | None:
    if not v:
        return v
    v = v.split(",")[0].strip()                       # drop ", Bengaluru" style suffixes
    v = re.sub(r"\bM\.?\s?Chinnaswamy", "M Chinnaswamy", v)
    v = re.sub(r"\bPunjab Cricket Association (IS Bindra )?Stadium", "Punjab Cricket Association IS Bindra Stadium", v)
    v = v.replace("Feroz Shah Kotla", "Arun Jaitley Stadium")
    v = v.replace("Sardar Patel Stadium", "Narendra Modi Stadium")
    v = re.sub(r"\s+", " ", v)
    return v


def phase(comp: str, over_number: int) -> str:
    if comp == "ODI":
        return "powerplay" if over_number <= 10 else ("death" if over_number >= 41 else "middle")
    return "powerplay" if over_number <= 6 else ("death" if over_number >= 16 else "middle")


def download(raw_dir: Path, force: bool = False) -> None:
    raw_dir.mkdir(parents=True, exist_ok=True)
    for comp, name in SOURCES.items():
        target = raw_dir / name
        if not force and target.exists() and any(target.glob("*.json")):
            continue
        url = f"https://cricsheet.org/downloads/{name}.zip"
        log.info("downloading %s", url)
        req = urllib.request.Request(url, headers={"User-Agent": "Howzat/1.0"})
        with urllib.request.urlopen(req, timeout=300) as r:
            zipfile.ZipFile(io.BytesIO(r.read())).extractall(target)


def load_match(con: sqlite3.Connection, comp: str, mid: int, d: dict) -> int:
    info = d["info"]
    teams = info["teams"]
    outcome = info.get("outcome", {})
    by = outcome.get("by", {})
    if outcome.get("winner"):
        result = "win"
    else:
        result = outcome.get("result", "no result")
    date = info["dates"][0]
    con.execute(
        "INSERT OR REPLACE INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        # Season = calendar year of the match. Cricsheet writes some IPL seasons as '2007/08'
        # (the 2008 season) and '2009/10' (2010); taking the first 4 chars mislabels them.
        (mid, comp, info.get("gender", "male"), date[:4],
         date, int(date[:4]), info.get("city"), normalise_venue(info.get("venue")),
         teams[0], teams[1], info.get("toss", {}).get("winner"), info.get("toss", {}).get("decision"),
         outcome.get("winner"), result, by.get("runs"), by.get("wickets"), outcome.get("method"),
         (info.get("event") or {}).get("stage"), (info.get("player_of_match") or [None])[0]))
    people = (info.get("registry") or {}).get("people", {})
    for name, pid in people.items():
        con.execute("INSERT OR IGNORE INTO players VALUES (?,?,?)",
                    (pid, name, name.split()[-1].lower()))
    for team, plist in (info.get("players") or {}).items():
        con.execute("INSERT OR IGNORE INTO teams VALUES (?,?,?,?)",
                    (team, FRANCHISE.get(team, team), SHORT.get(team), info.get("team_type")))
        for p in plist:
            if p in people:
                con.execute("INSERT OR IGNORE INTO match_players VALUES (?,?,?)", (mid, team, people[p]))

    rows = []
    for inn_no, inn in enumerate(d.get("innings", []), start=1):
        bat = inn["team"]
        bowl = teams[1] if bat == teams[0] else teams[0]
        sup = int(bool(inn.get("super_over")))
        for ov in inn.get("overs", []):
            over_number = ov["over"] + 1
            ph = phase(comp, over_number)
            for k, b in enumerate(ov["deliveries"], start=1):
                ex = b.get("extras", {})
                wides, nbs = ex.get("wides", 0), ex.get("noballs", 0)
                rb = b["runs"]["batter"]
                legal = int(wides == 0 and nbs == 0)
                w = (b.get("wickets") or [None])[0]
                kind = w["kind"] if w else None
                fielder = None
                if w and w.get("fielders"):
                    fielder = people.get(w["fielders"][0].get("name"))
                rows.append((
                    mid, inn_no, sup, bat, bowl, over_number, k, ph,
                    people.get(b["batter"], b["batter"]), people.get(b["bowler"], b["bowler"]),
                    people.get(b["non_striker"], b["non_striker"]),
                    rb, b["runs"]["extras"], b["runs"]["total"], wides, nbs,
                    ex.get("byes", 0), ex.get("legbyes", 0), legal,
                    int(rb == 4 and not b["runs"].get("non_boundary")), int(rb == 6),
                    int(legal and rb == 0 and wides == 0 and nbs == 0),
                    int(w is not None), kind,
                    people.get(w["player_out"], w["player_out"]) if w else None,
                    int(kind in BOWLER_KINDS), fielder))
    con.executemany(f"INSERT INTO deliveries VALUES ({','.join('?' * 27)})", rows)
    return len(rows)


def build(raw_dir: Path | None = None, db_path: Path | None = None,
          force_download: bool = False) -> dict:
    raw_dir = raw_dir or settings.raw_dir
    db_path = db_path or settings.db_path
    download(raw_dir, force=force_download)
    tmp = db_path.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;")
    con.executescript(SCHEMA)
    n_matches = n_balls = 0
    for comp, name in SOURCES.items():
        for f in sorted((raw_dir / name).glob("*.json")):
            d = json.loads(f.read_text(encoding="utf-8"))
            n_balls += load_match(con, comp, int(f.stem), d)
            n_matches += 1
        con.commit()
        log.info("%s loaded (running: %d matches, %d deliveries)", comp, n_matches, n_balls)
    for name in ("batting_innings", "bowling_innings"):
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM v_{name}")
        con.execute(f"CREATE INDEX ix_{name}_player ON {name} (player_id)")
        con.execute(f"CREATE INDEX ix_{name}_match ON {name} (match_id)")
    con.execute("ANALYZE")
    con.commit()
    con.close()
    tmp.replace(db_path)     # atomic swap: the API never sees a half-built database
    return {"matches": n_matches, "deliveries": n_balls}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    print(build())
