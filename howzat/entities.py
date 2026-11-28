"""Entity linking for players, teams and venues.

Cricsheet stores players as initials + surname ('V Kohli', 'JJ Bumrah', 'RG Sharma'), but people
type 'Virat', 'bumrah', 'Hitman' or 'Rohit Sharma'. The linker scores candidates by surname
match, initial agreement, curated nicknames and popularity (matches played), and returns the
top candidates with context so the agent (or the user) can disambiguate.
"""
from __future__ import annotations

import math
import re
import sqlite3
from difflib import SequenceMatcher, get_close_matches
from functools import lru_cache

from .sqlrun import connect_ro

NICKNAMES = {
    "virat": "V Kohli", "king kohli": "V Kohli", "rohit": "RG Sharma", "hitman": "RG Sharma",
    "dhoni": "MS Dhoni", "mahi": "MS Dhoni", "thala": "MS Dhoni", "sachin": "SR Tendulkar",
    "bumrah": "JJ Bumrah", "jassi": "JJ Bumrah", "jaddu": "RA Jadeja", "jadeja": "RA Jadeja",
    "abd": "AB de Villiers", "ab de villiers": "AB de Villiers", "mr 360": "AB de Villiers",
    "gayle": "CH Gayle", "universe boss": "CH Gayle", "sky": "SA Yadav",
    "suryakumar": "SA Yadav", "surya": "SA Yadav", "hardik": "HH Pandya", "rashid": "Rashid Khan",
    "pant": "RR Pant", "rishabh": "RR Pant", "gill": "Shubman Gill", "shubman": "Shubman Gill",
    "kl rahul": "KL Rahul", "rahul": "KL Rahul", "ashwin": "R Ashwin", "chahal": "YS Chahal",
    "bhuvi": "B Kumar", "bhuvneshwar": "B Kumar", "shami": "Mohammed Shami",
    "siraj": "Mohammed Siraj", "warner": "DA Warner", "russell": "AD Russell",
    "narine": "SP Narine", "raina": "SK Raina", "yuvraj": "Yuvraj Singh", "yuvi": "Yuvraj Singh",
    "gambhir": "G Gambhir", "dhawan": "S Dhawan", "gabbar": "S Dhawan", "pollard": "KA Pollard",
    "malinga": "SL Malinga", "smriti": "S Mandhana", "mandhana": "S Mandhana",
    "harmanpreet": "H Kaur", "mithali": "M Raj", "babar": "Babar Azam", "kane": "KS Williamson",
    "root": "JE Root", "stokes": "BA Stokes", "buttler": "JC Buttler", "starc": "MA Starc",
    "cummins": "PJ Cummins", "maxwell": "GJ Maxwell", "head": "TM Head", "jaiswal": "YBK Jaiswal",
    "yashasvi": "YBK Jaiswal", "abhishek": "Abhishek Sharma", "sanju": "SV Samson",
    "samson": "SV Samson", "iyer": "SS Iyer", "shreyas": "SS Iyer", "axar": "AR Patel",
    "kuldeep": "Kuldeep Yadav", "arshdeep": "Arshdeep Singh",
}
TEAM_ALIASES = {
    "csk": "Chennai Super Kings", "chennai": "Chennai Super Kings", "mi": "Mumbai Indians",
    "mumbai": "Mumbai Indians", "rcb": "Royal Challengers Bengaluru",
    "bangalore": "Royal Challengers Bengaluru", "bengaluru": "Royal Challengers Bengaluru",
    "kkr": "Kolkata Knight Riders", "kolkata": "Kolkata Knight Riders",
    "srh": "Sunrisers Hyderabad", "hyderabad": "Sunrisers Hyderabad", "dc": "Delhi Capitals",
    "delhi": "Delhi Capitals", "pbks": "Punjab Kings", "punjab": "Punjab Kings",
    "kxip": "Kings XI Punjab", "rr": "Rajasthan Royals", "rajasthan": "Rajasthan Royals",
    "lsg": "Lucknow Super Giants", "lucknow": "Lucknow Super Giants", "gt": "Gujarat Titans",
    "gujarat": "Gujarat Titans", "team india": "India", "men in blue": "India",
    "aussies": "Australia", "proteas": "South Africa", "kiwis": "New Zealand", "blackcaps": "New Zealand",
}
VENUE_ALIASES = {
    "chepauk": "MA Chidambaram Stadium", "eden": "Eden Gardens", "wankhede": "Wankhede Stadium",
    "chinnaswamy": "M Chinnaswamy Stadium", "kotla": "Arun Jaitley Stadium",
    "motera": "Narendra Modi Stadium", "mcg": "Melbourne Cricket Ground",
    "scg": "Sydney Cricket Ground", "lords": "Lord's",
}


@lru_cache(maxsize=1)
def _players() -> list[dict]:
    con = connect_ro()
    con.row_factory = sqlite3.Row
    rows = con.execute("""
        SELECT p.player_id, p.name, p.surname, COUNT(mp.match_id) AS n_matches,
               MIN(m.year) AS first_year, MAX(m.year) AS last_year,
               GROUP_CONCAT(DISTINCT m.competition) AS comps,
               MAX(m.gender) AS gender
        FROM players p
        JOIN match_players mp ON mp.player_id = p.player_id
        JOIN matches m ON m.match_id = mp.match_id
        GROUP BY p.player_id""").fetchall()
    con.close()
    return [dict(r) for r in rows]


@lru_cache(maxsize=1)
def _teams() -> list[str]:
    con = connect_ro()
    out = [r[0] for r in con.execute("SELECT name FROM teams")]
    con.close()
    return out


@lru_cache(maxsize=1)
def _franchises() -> dict[str, list[str]]:
    """name -> every name the same franchise has played under (e.g. RCB Bangalore/Bengaluru)."""
    con = connect_ro()
    groups: dict[str, list[str]] = {}
    for name, fr in con.execute("SELECT name, franchise FROM teams"):
        groups.setdefault(fr, []).append(name)
    con.close()
    return {n: sorted(g) for g in groups.values() for n in g}


def _with_history(name: str, conf: float) -> dict:
    names = _franchises().get(name, [name])
    d = {"name": name, "confidence": conf}
    if len(names) > 1:
        d["all_names"] = names
        d["note"] = "Franchise was renamed; filter with IN (all_names) to cover every season."
    return d


@lru_cache(maxsize=1)
def _venues() -> list[str]:
    con = connect_ro()
    out = [r[0] for r in con.execute("SELECT DISTINCT venue FROM matches WHERE venue IS NOT NULL")]
    con.close()
    return out


def _initials(name: str) -> str:
    parts = name.split()
    first = parts[0] if len(parts) > 1 else ""
    return first if first.isupper() else first[:1].upper()


def link_player(mention: str, k: int = 3) -> list[dict]:
    m = re.sub(r"[^a-z' ]", " ", mention.lower()).strip()
    m = re.sub(r"\s+", " ", m)
    players = _players()
    by_name = {p["name"].lower(): p for p in players}
    scored: dict[str, float] = {}
    if m in NICKNAMES and NICKNAMES[m].lower() in by_name:
        scored[by_name[NICKNAMES[m].lower()]["player_id"]] = 100.0
    if m in by_name:
        scored[by_name[m]["player_id"]] = max(scored.get(by_name[m]["player_id"], 0), 90.0)
    toks = m.split()
    if toks:
        last, first = toks[-1], toks[0] if len(toks) > 1 else ""
        for p in players:
            s = 0.0
            if p["surname"] == last:
                s = 40.0
                ini = _initials(p["name"])
                if first:
                    s += 25.0 if ini.startswith(first[0].upper()) else -20.0
            elif len(last) > 3 and last in p["name"].lower():
                s = 20.0
            elif len(last) > 4 and SequenceMatcher(None, last, p["surname"]).ratio() > 0.85:
                s = 15.0                                   # typo tolerance: 'bumra' -> bumrah
            if s > 0:
                s += 8.0 * math.log1p(p["n_matches"])      # popularity prior
                scored[p["player_id"]] = max(scored.get(p["player_id"], 0), s)
    best = sorted(scored.items(), key=lambda kv: -kv[1])[:k]
    idx = {p["player_id"]: p for p in players}
    return [{"player_id": pid, "name": idx[pid]["name"], "matches": idx[pid]["n_matches"],
             "years": f"{idx[pid]['first_year']}-{idx[pid]['last_year']}",
             "competitions": idx[pid]["comps"], "gender": idx[pid]["gender"],
             "confidence": round(min(1.0, s / 100), 2)} for pid, s in best]


def link_team(mention: str, k: int = 3) -> list[dict]:
    m = mention.lower().strip()
    teams = _teams()
    if m in TEAM_ALIASES:
        return [_with_history(TEAM_ALIASES[m], 1.0)]
    exact = [t for t in teams if t.lower() == m]
    if exact:
        return [_with_history(exact[0], 1.0)]
    close = get_close_matches(mention, teams, n=k, cutoff=0.5) or \
        [t for t in teams if m in t.lower()][:k]
    return [_with_history(t, 0.7) for t in close]


def link_venue(mention: str, k: int = 3) -> list[dict]:
    m = mention.lower().strip()
    venues = _venues()
    for alias, v in VENUE_ALIASES.items():
        if alias in m:
            hits = [x for x in venues if x.lower().startswith(v.lower())]
            if hits:
                return [{"name": hits[0], "confidence": 1.0}]
    sub = [v for v in venues if m in v.lower()]
    close = sub[:k] or get_close_matches(mention, venues, n=k, cutoff=0.5)
    return [{"name": v, "confidence": 0.8} for v in close]


def find_entity(name: str, kind: str = "player") -> dict:
    fn = {"player": link_player, "team": link_team, "venue": link_venue}.get(kind, link_player)
    cands = fn(name)
    return {"query": name, "kind": kind, "candidates": cands,
            "note": "Use the top candidate unless the question's context (years, gender, "
                    "competition) points to another one." if cands else "No match found."}
