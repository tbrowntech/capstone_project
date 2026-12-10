import ast
import difflib
import itertools
import json
import subprocess
import sys
import tempfile

from ModelOutput import ModelOutput
from PairwiseComparison import PairwiseComparison, CROSS_MODEL, WITHIN_MODEL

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
        self._tests = {}      # task_id -> (function_name, [(inputs, expected)])
        self._outcomes = {}   # (output_id, source_code) -> results per test

    # ---------- running code ----------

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

    def _task_tests(self, task_id):
        """Return (function_name, [(inputs, expected_output), ...]) for a task."""
        if task_id not in self._tests:
            name = self.conn.execute(
                "SELECT function_name FROM task WHERE task_id = ?",
                (task_id,)).fetchone()["function_name"]
            rows = self.conn.execute(
                """SELECT inputs, expected_output FROM test_case
                   WHERE task_id = ? ORDER BY test_id""", (task_id,)).fetchall()
            self._tests[task_id] = (name, [(json.loads(r["inputs"]),
                                            json.loads(r["expected_output"]))
                                           for r in rows])
        return self._tests[task_id]

    def get_outcomes(self, output):
        """Run an output on every test input once and remember the results.
        Keyed on the code, so a replaced output is run again."""
        key = (output.output_id, output.source_code)
        if key not in self._outcomes:
            name, tests = self._task_tests(output.task_id)
            self._outcomes[key] = [
                self.execute_function(output.source_code, name, inputs)
                for inputs, _ in tests]
        return self._outcomes[key]

    def run_tests(self, output_id):
        """Run one saved output against its task's test cases, save the
        counts, and return (tests_passed, tests_run)."""
        output = ModelOutput.load(self.conn, output_id)
        _, tests = self._task_tests(output.task_id)
        passed = 0
        first_error = None
        for (_, expected), result in zip(tests, self.get_outcomes(output)):
            if result["ok"] and result["result"] == expected:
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

    # ---------- the three pair measures ----------

    def behavioral_disagreement(self, a, b):
        """Share of the task's test inputs on which two solutions behave
        differently. Two solutions that both fail on an input agree on it."""
        outcomes_a, outcomes_b = self.get_outcomes(a), self.get_outcomes(b)
        if not outcomes_a:
            return None
        differ = sum(1 for x, y in zip(outcomes_a, outcomes_b)
                     if self._signature(x) != self._signature(y))
        return differ / len(outcomes_a)

    @staticmethod
    def _signature(result):
        return ("ok", result["result"]) if result["ok"] else ("error",)

    def measure_code_structure(self, a, b):
        """Structural difference from 0 (same structure) to 1 (completely
        different), or None if either solution does not parse."""
        types_a = self._node_types(a.source_code)
        types_b = self._node_types(b.source_code)
        if types_a is None or types_b is None:
            return None
        matcher = difflib.SequenceMatcher(None, types_a, types_b, autojunk=False)
        return 1 - matcher.ratio()

    @staticmethod
    def _node_types(source):
        """Flatten code into a list of syntax-node types. Names, values,
        comments, and docstrings are ignored."""
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return None
        for node in list(ast.walk(tree)):
            if (isinstance(node, (ast.Module, ast.FunctionDef,
                                  ast.AsyncFunctionDef, ast.ClassDef))
                    and node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)
                    and isinstance(node.body[0].value.value, str)):
                node.body = node.body[1:]
        return [type(n).__name__ for n in ast.walk(tree)]

    def dependency_overlap(self, a, b):
        """Shared imports divided by all imports in either solution, or
        None if either solution does not parse. No imports in both gives 1."""
        imports_a, imports_b = a.extract_imports(), b.extract_imports()
        if imports_a is None or imports_b is None:
            return None
        union = imports_a | imports_b
        if not union:
            return 1.0
        return len(imports_a & imports_b) / len(union)

    # ---------- comparing pairs ----------

    def compare_within_model(self, task_id):
        """Compare every pair of runs from the same model for one task."""
        return self._compare_task(task_id, WITHIN_MODEL)

    def compare_across_models(self, task_id):
        """Compare every pair of outputs from different models for one task."""
        return self._compare_task(task_id, CROSS_MODEL)

    def _compare_task(self, task_id, comparison_type):
        outputs = ModelOutput.load_for_task(self.conn, task_id)
        comparisons = []
        for a, b in itertools.combinations(outputs, 2):
            same_model = a.model_id == b.model_id
            if same_model == (comparison_type == WITHIN_MODEL):
                comparisons.append(self._save_pair(a, b, comparison_type))
        self.conn.commit()
        return comparisons

    def _save_pair(self, a, b, comparison_type):
        first, second = sorted((a, b), key=lambda o: o.output_id)
        pair = PairwiseComparison(
            first.output_id, second.output_id, comparison_type,
            behavioral_disagreement=self.behavioral_disagreement(first, second),
            structure_score=self.measure_code_structure(first, second),
            dependency_overlap=self.dependency_overlap(first, second))
        self.conn.execute(
            """INSERT INTO pairwise_comparison
               (output_a_id, output_b_id, comparison_type,
                behavioral_disagreement, structure_score, dependency_overlap)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT (output_a_id, output_b_id) DO UPDATE SET
                 comparison_type = excluded.comparison_type,
                 behavioral_disagreement = excluded.behavioral_disagreement,
                 structure_score = excluded.structure_score,
                 dependency_overlap = excluded.dependency_overlap""",
            (pair.output_a_id, pair.output_b_id, pair.comparison_type,
             pair.behavioral_disagreement, pair.structure_score,
             pair.dependency_overlap))
        pair.comparison_id = self.conn.execute(
            """SELECT comparison_id FROM pairwise_comparison
               WHERE output_a_id = ? AND output_b_id = ?""",
            (pair.output_a_id, pair.output_b_id)).fetchone()["comparison_id"]
        return pair

    # ---------- consensus and the full analysis ----------

    def consensus_deviation(self, output):
        """Average behavioral disagreement between this output and every
        output from the other models for the same task. Saves the value and
        returns it, or returns None if no other model has an output."""
        others = [o for o in ModelOutput.load_for_task(self.conn, output.task_id)
                  if o.model_id != output.model_id]
        values = [self.behavioral_disagreement(output, o) for o in others]
        values = [v for v in values if v is not None]
        if not values:
            return None
        deviation = sum(values) / len(values)
        self.conn.execute(
            "UPDATE model_output SET consensus_deviation = ? WHERE output_id = ?",
            (deviation, output.output_id))
        self.conn.commit()
        return deviation

    def run_analysis(self, task_ids=None):
        """Run tests, compare pairs, and calculate consensus deviation for
        the given tasks (all tasks with outputs if none are given).
        Returns a summary dictionary."""
        if task_ids is None:
            task_ids = [r["task_id"] for r in self.conn.execute(
                "SELECT DISTINCT task_id FROM model_output ORDER BY task_id")]
        if not task_ids:
            raise ValueError(
                "No outputs imported. Import outputs before running the analysis.")

        summary = {"tasks": len(task_ids), "outputs": 0, "within": 0, "cross": 0}
        for task_id in task_ids:
            outputs = ModelOutput.load_for_task(self.conn, task_id)
            for output in outputs:
                self.run_tests(output.output_id)
            summary["within"] += len(self.compare_within_model(task_id))
            summary["cross"] += len(self.compare_across_models(task_id))
            for output in outputs:
                self.consensus_deviation(output)
            summary["outputs"] += len(outputs)
        return summary