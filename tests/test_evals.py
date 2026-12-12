import json
from pathlib import Path

from evals.run_evals import matches
from health_agent import db
from health_agent.guardrails import validate_sql

GOLDEN = json.loads((Path(__file__).resolve().parent.parent / "evals" / "golden.json").read_text())


def test_golden_sql_is_valid_and_governed():
    for case in GOLDEN:
        guard = validate_sql(case["sql"], db.list_tables())
        assert db.run_query(guard.sql)["row_count"] > 0, case["question"]


def test_result_matching():
    assert matches([["North", 10]], [["North", 10]])
    assert matches([[33.33]], [[33.3333]])
    assert matches([["North", 10]], [["North", "N", 10]])  # extra columns are fine
    assert not matches([["North", 10]], [["North", 11]])
