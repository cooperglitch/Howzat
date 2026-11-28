"""Unit tests: SQL safety, scoring rules, phases, venue normalisation, entity linking."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bench"))

from howzat.ingest import normalise_venue, phase  # noqa: E402
from howzat.sqlrun import UnsafeSQL, check_sql  # noqa: E402
from run import results_match  # noqa: E402

DB_READY = (ROOT / "data" / "howzat.db").exists()


@pytest.mark.parametrize("sql", [
    "DROP TABLE players", "SELECT 1; DELETE FROM players", "PRAGMA writable_schema=1",
    "ATTACH DATABASE 'x' AS y", "UPDATE players SET name='x'",
])
def test_unsafe_sql_is_rejected(sql):
    with pytest.raises(UnsafeSQL):
        check_sql(sql)


def test_safe_sql_passes():
    assert check_sql("WITH t AS (SELECT 1) SELECT * FROM t;").startswith("WITH")
    assert check_sql("-- comment\nSELECT * FROM players")


def test_phases():
    assert phase("IPL", 6) == "powerplay" and phase("IPL", 7) == "middle" and phase("IPL", 16) == "death"
    assert phase("ODI", 10) == "powerplay" and phase("ODI", 41) == "death"


def test_venue_normalisation():
    assert normalise_venue("M.Chinnaswamy Stadium, Bengaluru") == "M Chinnaswamy Stadium"
    assert normalise_venue("Feroz Shah Kotla") == "Arun Jaitley Stadium"


def test_execution_match_rules():
    assert results_match([[9336]], [[9336.0]], False)
    assert results_match([["V Kohli", 741]], [["V Kohli", 741, "RCB"]], False)
    assert not results_match([["V Kohli", 741]], [["V Kohli", 741], ["X", 700]], False)
    assert results_match([[134.8]], [[134.7962]], False)
    assert not results_match([["2020", 1], ["2021", 2]], [["2021", 2], ["2020", 1]], True)


@pytest.mark.skipif(not DB_READY, reason="warehouse not built")
def test_entity_linking_hard_cases():
    from howzat.entities import find_entity
    top = lambda q, k="player": find_entity(q, k)["candidates"][0]["name"]  # noqa: E731
    assert top("Hitman") == "RG Sharma"
    assert top("Virat Kohli") == "V Kohli"
    assert top("Bumra") == "JJ Bumrah"            # typo
    assert top("chepauk", "venue") == "MA Chidambaram Stadium"
    rcb = find_entity("RCB", "team")["candidates"][0]
    assert set(rcb["all_names"]) == {"Royal Challengers Bangalore", "Royal Challengers Bengaluru"}
