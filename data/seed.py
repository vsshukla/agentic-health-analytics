"""Create a small synthetic epidemiology database (no real patient data)."""

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

DB = Path(__file__).resolve().parent / "health.db"

REGIONS = [("North", 4_200_000), ("South", 3_100_000), ("East", 2_700_000), ("West", 3_900_000)]
DISEASES = [
    ("Influenza", "Respiratory"),
    ("Dengue", "Vector-borne"),
    ("Diabetes Type 2", "Chronic"),
    ("Tuberculosis", "Respiratory"),
    ("Hypertension", "Chronic"),
]


def main() -> None:
    random.seed(42)
    DB.unlink(missing_ok=True)
    conn = sqlite3.connect(DB)
    c = conn.cursor()
    c.executescript(
        """
        CREATE TABLE regions(region_id INTEGER PRIMARY KEY, name TEXT, population INTEGER);
        CREATE TABLE diseases(disease_id INTEGER PRIMARY KEY, name TEXT, category TEXT);
        CREATE TABLE cases(
            case_id INTEGER PRIMARY KEY,
            region_id INTEGER REFERENCES regions(region_id),
            disease_id INTEGER REFERENCES diseases(disease_id),
            report_date TEXT,
            age_group TEXT,
            sex TEXT,
            hospitalized INTEGER,
            outcome TEXT
        );
        """
    )
    c.executemany("INSERT INTO regions(name, population) VALUES (?, ?)", REGIONS)
    c.executemany("INSERT INTO diseases(name, category) VALUES (?, ?)", DISEASES)

    start = date(2025, 1, 1)
    rows = []
    for _ in range(5000):
        d = start + timedelta(days=random.randint(0, 364))
        disease = random.randint(1, len(DISEASES))
        hosp = 1 if random.random() < (0.25 if disease in (2, 4) else 0.08) else 0
        outcome = random.choices(["recovered", "ongoing", "deceased"], [0.85, 0.13, 0.02])[0]
        rows.append(
            (
                random.randint(1, len(REGIONS)),
                disease,
                d.isoformat(),
                random.choice(["0-17", "18-39", "40-59", "60+"]),
                random.choice(["F", "M"]),
                hosp,
                outcome,
            )
        )
    c.executemany(
        "INSERT INTO cases(region_id, disease_id, report_date, age_group, sex, hospitalized, outcome) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    conn.close()
    print(f"Created {DB} with {len(rows)} synthetic cases.")


if __name__ == "__main__":
    main()
