import pytest

from health_agent.guardrails import UnsafeSQLError, clean_sql, validate_sql

TABLES = ["cases", "regions", "diseases"]


def test_clean_sql_strips_fences_and_semicolon():
    assert clean_sql("```sql\nSELECT 1;\n```") == "SELECT 1"


def test_adds_row_limit_and_keeps_existing():
    assert validate_sql("SELECT name FROM regions", TABLES).sql.endswith("LIMIT 200")
    assert validate_sql("SELECT name FROM regions LIMIT 5", TABLES).sql.endswith("LIMIT 5")


def test_approval_depends_on_outer_aggregation():
    g = validate_sql(
        "WITH h AS (SELECT region_id, COUNT(*) n FROM cases GROUP BY region_id) "
        "SELECT r.name, h.n FROM h JOIN regions r ON r.region_id = h.region_id ORDER BY h.n DESC",
        TABLES,
    )
    assert g.tables == {"cases", "regions"}
    assert g.needs_approval is True  # outer query is not aggregated: conservative by design

    g2 = validate_sql("SELECT disease_id, AVG(hospitalized) FROM cases GROUP BY disease_id", TABLES)
    assert g2.needs_approval is False


def test_patient_level_rows_need_approval():
    g = validate_sql("SELECT case_id, age_group FROM cases WHERE outcome = 'deceased'", TABLES)
    assert g.needs_approval and "patient-level" in g.reason


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM cases",
        "DROP TABLE regions",
        "UPDATE cases SET outcome = 'x'",
        "INSERT INTO regions VALUES (9, 'x', 1)",
        "SELECT 1; DROP TABLE cases",
        "SELECT * FROM patients",
        "PRAGMA table_info(cases)",
        "SELECT FROM WHERE",
        "SELECT 1",
    ],
)
def test_unsafe_sql_is_blocked(sql):
    with pytest.raises(UnsafeSQLError):
        validate_sql(sql, TABLES)
