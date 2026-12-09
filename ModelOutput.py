# model output code here
import ast
from dataclasses import dataclass
from typing import Optional


@dataclass
class ModelOutput:
    output_id: int
    task_id: int
    model_id: int
    model_name: str
    blind_label: str
    run_number: int
    displayed_version: str
    collected_date: str
    source_code: str
    tests_passed: Optional[int] = None
    tests_run: Optional[int] = None
    error_message: Optional[str] = None
    consensus_deviation: Optional[float] = None
    flagged: bool = False

    @classmethod
    def from_row(cls, row):
        return cls(
            output_id=row["output_id"], task_id=row["task_id"],
            model_id=row["model_id"], model_name=row["model_name"],
            blind_label=row["blind_label"], run_number=row["run_number"],
            displayed_version=row["displayed_version"],
            collected_date=row["collected_date"],
            source_code=row["source_code"],
            tests_passed=row["tests_passed"], tests_run=row["tests_run"],
            error_message=row["error_message"],
            consensus_deviation=row["consensus_deviation"],
            flagged=bool(row["flagged"]))

    @classmethod
    def load(cls, conn, output_id):
        """Load one output by ID, or return None if it does not exist."""
        row = conn.execute(
            """SELECT o.*, m.name AS model_name
               FROM model_output o JOIN ai_model m ON o.model_id = m.model_id
               WHERE o.output_id = ?""", (output_id,)).fetchone()
        return cls.from_row(row) if row else None

    @classmethod
    def load_for_task(cls, conn, task_id):
        """Load every output for a task, ordered by model and run number."""
        rows = conn.execute(
            """SELECT o.*, m.name AS model_name
               FROM model_output o JOIN ai_model m ON o.model_id = m.model_id
               WHERE o.task_id = ?
               ORDER BY o.model_id, o.run_number""", (task_id,)).fetchall()
        return [cls.from_row(r) for r in rows]

    def extract_imports(self):
        """Return the set of top-level modules this solution imports, or None
        if the code does not parse."""
        try:
            tree = ast.parse(self.source_code)
        except SyntaxError:
            return None
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    modules.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module and node.level == 0:
                    modules.add(node.module.split(".")[0])
        return modules

    def failure_rate(self):
        """Return the share of test cases failed, or None if tests have not run."""
        if not self.tests_run:
            return None
        return 1 - self.tests_passed / self.tests_run