import sqlite3

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS task (
    task_id       INTEGER PRIMARY KEY,
    prompt        TEXT NOT NULL,
    function_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS test_case (
    test_id         INTEGER PRIMARY KEY,
    task_id         INTEGER NOT NULL REFERENCES task(task_id),
    inputs          TEXT NOT NULL,
    expected_output TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_model (
    model_id   INTEGER PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE,
    tier       TEXT NOT NULL DEFAULT 'free'
);

CREATE TABLE IF NOT EXISTS model_output (
    output_id           INTEGER PRIMARY KEY,
    task_id             INTEGER NOT NULL REFERENCES task(task_id),
    model_id            INTEGER NOT NULL REFERENCES ai_model(model_id),
    blind_label         TEXT NOT NULL,
    run_number          INTEGER NOT NULL CHECK (run_number > 0),
    displayed_version   TEXT NOT NULL,
    collected_date      TEXT NOT NULL,
    source_code         TEXT NOT NULL,
    tests_passed        INTEGER,
    tests_run           INTEGER,
    error_message       TEXT,
    consensus_deviation REAL,
    flagged             INTEGER NOT NULL DEFAULT 0 CHECK (flagged IN (0, 1)),
    UNIQUE (task_id, model_id, run_number)
);

CREATE TABLE IF NOT EXISTS pairwise_comparison (
    comparison_id INTEGER PRIMARY KEY,
    output_a_id   INTEGER NOT NULL REFERENCES model_output(output_id),
    output_b_id   INTEGER NOT NULL REFERENCES model_output(output_id),
    comparison_type TEXT NOT NULL CHECK (comparison_type IN ('cross-model', 'within_model')),
    behavioral_disagreement REAL,
    structure_score REAL,
    dependency_overlap REAL,
    CHECK (output_a_id < output_b_id),
    UNIQUE (output_a_id, output_b_id)
);
"""

def get_connection(db_path="ai_agent_analyzer.db"):
    """Get a connection to the SQLite database."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.row_factory = sqlite3.Row
    return conn

def create_schema(conn):
    """Create the database schema."""
    conn.executescript(SCHEMA)
    conn.executemany(
        "INSERT OR IGNORE INTO ai_model (name) VALUES (?)",
        [("ChatGPT",), ("Claude",), ("Gemini",)],
    )
    conn.commit()

if __name__ == "__main__":
    conn = get_connection()
    create_schema(conn)
    print("Tables:", [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")])