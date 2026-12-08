import random
import sqlite3
from datetime import datetime

LABELS = ["ChatGPT", "Claude", "Gemini"]

class DuplicateOutputError(Exception):
    """Raised when an output with the same task_id, model_id, and run_number already exists."""

class OutputImporter:
    def __init__(self, db_path):
        self.conn = conn

    def validate_input(self, task_id, model_name, displayed_version,
                       collected_date, run_number, source_code):
        """Return a list of error messages. An empty list mena the input is valid.
        Checks that fields are filled and the code is not empty. It does not
        check that the code parses, because a syntax error is a real result"""
        errors = []

        if not self.conn.execute("SELECT 1 FROM tasks WHERE task_id = ?", (task_id,)).fetchone():
            errors.append("Select a valid task.")

        if not model_name or not str(model_name).strip():
            errors.append("Model name is required.")
        elif not self._model_id(model_name):
            errors.append(f"Unknown model: {model_name}.")

        if not displayed_version or not str(displayed_version).strip():
            errors.append("Displayed version is required.")

        try:
            datetime.strptime(str(collected_date), "%Y-%m-%d")
        except ValueError:
            errors.append("Invalid date format. Please use YYYY-MM-DD.")

        try:
            if int(run_number) < 1:
                raise ValueError
        except (TypeError, ValueError):
            errors.append("Run number must be a positive integer.")

        if not source_code or not str(source_code).strip():
            errors.append("Code cannot be empty.")

        return errors

    def assign_blind_label(self, model_name):
        """Reuse lable given to this model, or pick unused at random."""
        row = self.conn.execute(
            """SELECT o.blind_label
               FROM model_output o JOIN ai_model m jON o.model_id = m.model_id
               WHERE m.name = ? LIMIT 1""", (model_name,)).fetchone()
        if row:
            return row["blind_label"]

        used = {r["blind_label"] for r in self.conn.execute(
            "SELECT DISTINCT blind_label FROM model_output")}
        free = [label for label in LABELS if label not in used]
        if not free:
            raise RuntimeError("No free blind labels available.")
        return random.choice(free)

    def save_output(self, task_id, model_name, displayed_version,
                    collected_date, run_number, source_code, blind_label, 
                    replace=False):
        """Save the output to the database. Raises DuplicateOutputError if a duplicate exists."""
        model_id = self._model_id(model_name)
        run_number = int(run_number)

        existing = self.conn.execute(
            """SELECT output_id FROM model_output
               WHERE task_id = ? AND model_id = ? AND run_number = ?""",
            (task_id, model_id, run_number)).fetchone()

        if existing and not replace:
            raise DuplicateOutputError(
                f"{model_name } run {run_number} already exists for this task.")

        if existing:
            output_id = existing["output_id"]
            # Old output will be replaced, so we can update it
            self.conn.execute(
                """DELETE FROM pairwise_comparison
                   WHERE output_a_id = ? OR output_b_id = ?""",
                (output_id, output_id))
            self.conn.execute(
                """UPDATE model_output
                   SET displayed_version = ?, collected_date = ?, source_code = ?, 
                       blind_label = ?, tests_passed = NULL, tests_run = NULL, 
                       error_message = NULL, consensus_deviation = NULL, flagged = 0
                   WHERE output_id = ?""",
                (displayed_version, collected_date, source_code,
                 blind_label, output_id))

        else:
            cur = self.conn.execute(
                """INSERT INTO model_output
                   (task_id, model_id, blind_label, run_number,
                    displayed_version, collected_date, source_code)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (task_id, model_id, blind_label, run_number,
                 displayed_version, collected_date, source_code))
            output_id = cur.lastrowid

        self.conn.commit()
        return output_id

    def import_output(self, task_id, model_name, displayed_version,
                      collected_date, run_number, source_code, replace=False):
        """Validate, label, and save one output (the Import Model Outputs flow)."""
        errors = self.validate_input(task_id, model_name, displayed_version,
                                     collected_date, run_number, source_code)
        if errors:
            raise ValueError(" ".join(errors))
        label = self.assign_blind_label(model_name)
        return self.save_output(task_id, model_name, displayed_version,
                                collected_date, run_number, source_code,
                                label, replace)

    def _model_id(self, model_name):
        row = self.conn.execute(
            "SELECT model_id FROM ai_model WHERE name = ?",
            (str(model_name).strip(),)).fetchone()
        return row["model_id"] if row else None