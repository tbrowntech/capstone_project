# from PySide6.QtWidgets import QHBoxLayout

# button_row = QHBoxLayout()
# button_row.addStretch()
# for button in (enter_button, restart_button):
#     button_row.addWidget(button)
# button_row.addStretch()

# layout.addLayout(button_row)

import json
import subprocess
import sys
import tempfile

# This script runs inside a separate Python process for each test.
RUNNER = r'''
import contextlib, io, json, sys
data = json.load(sys.stdin)
try:
    namespace = {"__name__": "solution"}
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(data["source"], "<solution>", "exec"), namespace)
        result = namespace[data["function_name"]](*data["inputs"])
    print(json.dumps({"ok": True, "result": result}, default=repr))
except BaseException as e:
    print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}))
'''


class AnalysisEngine:
    def __init__(self, conn, timeout_seconds=5):
        self.conn = conn
        self.timeout_seconds = timeout_seconds

    def execute_function(self, source, function_name, inputs):
        """Run one function on one set of inputs in a separate process.
        Returns {"ok": True, "result": ...} or {"ok": False, "error": ...}."""
        payload = json.dumps({"source": source,
                              "function_name": function_name,
                              "inputs": inputs})
        with tempfile.TemporaryDirectory() as tmp:
            try:
                proc = subprocess.run(
                    [sys.executable, "-I", "-c", RUNNER],
                    input=payload, capture_output=True, text=True,
                    timeout=self.timeout_seconds, cwd=tmp)
            except subprocess.TimeoutExpired:
                return {"ok": False, "error": "Timeout"}

        lines = [l for l in proc.stdout.splitlines() if l.strip()]
        try:
            return json.loads(lines[-1])
        except (IndexError, json.JSONDecodeError):
            return {"ok": False,
                    "error": "No valid output: " + proc.stderr.strip()[:200]}

    def run_tests(self, output_id):
        """Run one saved output against its task's test cases, save the
        counts, and return (tests_passed, tests_run)."""
        out = self.conn.execute(
            "SELECT task_id, source_code FROM model_output WHERE output_id = ?",
            (output_id,)).fetchone()
        function_name = self.conn.execute(
            "SELECT function_name FROM task WHERE task_id = ?",
            (out["task_id"],)).fetchone()["function_name"]
        tests = self.conn.execute(
            """SELECT inputs, expected_output FROM test_case
               WHERE task_id = ? ORDER BY test_id""",
            (out["task_id"],)).fetchall()

        passed = 0
        first_error = None
        for test in tests:
            result = self.execute_function(
                out["source_code"], function_name, json.loads(test["inputs"]))
            if result["ok"] and result["result"] == json.loads(test["expected_output"]):
                passed += 1
            elif not result["ok"] and first_error is None:
                first_error = result["error"]

        self.conn.execute(
            """UPDATE model_output
               SET tests_passed = ?, tests_run = ?, error_message = ?
               WHERE output_id = ?""",
            (passed, len(tests), first_error, output_id))
        self.conn.commit()
        return passed, len(tests)