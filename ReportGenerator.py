# generate report code hereimport csv
import os
import random

from ModelOutput import ModelOutput
from StatisticalTests import (holm, label_shuffle_test, make_label_permutations,
                              spearman_test)

MEASURES = [("behavioral_disagreement", "Behavioral disagreement"),
            ("structure_score", "Structural difference"),
            ("dependency_overlap", "Dependency overlap")]


class ReportGenerator:
    def __init__(self, conn):
        self.conn = conn

    def build_comparison_view(self, task_id):
        """Return the data for the comparison screen: one row per solution
        (shown under its blind label) and average pair scores by pair type."""
        solutions = []
        for o in sorted(ModelOutput.load_for_task(self.conn, task_id),
                        key=lambda o: (o.blind_label, o.run_number)):
            solutions.append({
                "output_id": o.output_id, "label": o.blind_label,
                "run_number": o.run_number, "tests_passed": o.tests_passed,
                "tests_run": o.tests_run,
                "consensus_deviation": o.consensus_deviation,
                "flagged": o.flagged})

        pair_summary = [dict(r) for r in self.conn.execute(
            """SELECT c.comparison_type, COUNT(*) AS pairs,
                      AVG(c.behavioral_disagreement) AS behavioral,
                      AVG(c.structure_score) AS structure,
                      AVG(c.dependency_overlap) AS dependency
               FROM pairwise_comparison c
               JOIN model_output a ON c.output_a_id = a.output_id
               WHERE a.task_id = ?
               GROUP BY c.comparison_type ORDER BY c.comparison_type""",
            (task_id,))]
        return {"solutions": solutions, "pair_summary": pair_summary}

    def flag_for_review(self, output_id, flagged=True):
        """Mark or unmark a solution as needing closer review."""
        self.conn.execute(
            "UPDATE model_output SET flagged = ? WHERE output_id = ?",
            (1 if flagged else 0, output_id))
        self.conn.commit()

    def run_statistical_tests(self, seed=1, permutations=10000, task_id=None):
        """Test both research questions and return the results as text.
        Pass task_id to test one task, or leave it out to pool all tasks."""
        rng = random.Random(seed)
        query = """SELECT c.output_a_id, c.output_b_id, c.behavioral_disagreement,
                          c.structure_score, c.dependency_overlap,
                          a.task_id, a.model_id AS model_a, b.model_id AS model_b
                   FROM pairwise_comparison c
                   JOIN model_output a ON c.output_a_id = a.output_id
                   JOIN model_output b ON c.output_b_id = b.output_id"""
        params = ()
        if task_id is not None:
            query += " WHERE a.task_id = ?"
            params = (task_id,)
        rows = self.conn.execute(query, params).fetchall()
        if not rows:
            raise ValueError("No comparisons found. Run the analysis first.")

        labels_by_task = {}
        for r in rows:
            task_labels = labels_by_task.setdefault(r["task_id"], {})
            task_labels[r["output_a_id"]] = r["model_a"]
            task_labels[r["output_b_id"]] = r["model_b"]
        labels = {o: m for d in labels_by_task.values() for o, m in d.items()}
        shuffled = make_label_permutations(labels_by_task, permutations, rng)

        results = []
        for column, name in MEASURES:
            pairs = [(r["output_a_id"], r["output_b_id"], r[column])
                     for r in rows if r[column] is not None]
            results.append((name, label_shuffle_test(pairs, labels, shuffled)))
        adjusted = holm([r["p_value"] if r else None for _, r in results])

        scope = "all tasks pooled" if task_id is None else f"task {task_id}"
        lines = [f"RQ1: cross-model versus within-model pair scores ({scope})",
                 f"Permutation test, {permutations} shuffles of model labels "
                 f"within each task, seed {seed}. Holm correction across "
                 f"{len(MEASURES)} measures.", ""]
        for (name, result), adj in zip(results, adjusted):
            lines.append(name)
            if result is None:
                lines.append("  Not available: needs both cross-model and "
                             "within-model pairs with scores.")
            else:
                lines += [
                    f"  cross-model:  n = {result['n_cross']}, "
                    f"mean = {result['mean_cross']:.3f}",
                    f"  within-model: n = {result['n_within']}, "
                    f"mean = {result['mean_within']:.3f}",
                    f"  difference (cross - within): {result['difference']:.3f}",
                    f"  Cliff's delta: {result['cliffs_delta']:.2f}",
                    f"  p = {result['p_value']:.4f}, Holm-adjusted p = {adj:.4f}"]
            lines.append("")

        data = self.conn.execute(
            """SELECT consensus_deviation, tests_passed, tests_run
               FROM model_output o
               WHERE consensus_deviation IS NOT NULL AND tests_run > 0"""
            + (" AND task_id = ?" if task_id is not None else ""),
            params).fetchall()
        deviation = [r["consensus_deviation"] for r in data]
        failure = [1 - r["tests_passed"] / r["tests_run"] for r in data]
        lines.append("RQ2: consensus deviation and test failure rate")
        lines.append(f"Spearman rank correlation, permutation p-value, "
                     f"n = {len(data)} solutions.")
        rho, p = (spearman_test(deviation, failure, rng, permutations)
                  if len(data) > 2 else (None, None))
        if rho is None:
            lines.append("  Not defined: consensus deviation or failure rate "
                         "does not vary (or too few solutions).")
        else:
            lines.append(f"  rho = {rho:.3f}, p = {p:.4f}")
        return "\n".join(lines)

    def export_results(self, folder):
        """Write outputs.csv and pairs.csv to a folder and return their paths.
        The export includes model names so results can be reported."""
        outputs_path = os.path.join(folder, "outputs.csv")
        with open(outputs_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["output_id", "task", "model", "blind_label",
                             "run_number", "displayed_version", "collected_date",
                             "tests_passed", "tests_run", "consensus_deviation",
                             "flagged", "error_message"])
            for r in self.conn.execute(
                    """SELECT o.output_id, t.function_name, m.name, o.blind_label,
                              o.run_number, o.displayed_version, o.collected_date,
                              o.tests_passed, o.tests_run, o.consensus_deviation,
                              o.flagged, o.error_message
                       FROM model_output o
                       JOIN task t ON o.task_id = t.task_id
                       JOIN ai_model m ON o.model_id = m.model_id
                       ORDER BY o.task_id, o.model_id, o.run_number"""):
                writer.writerow(list(r))

        pairs_path = os.path.join(folder, "pairs.csv")
        with open(pairs_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["comparison_id", "task", "output_a_id", "output_b_id",
                             "comparison_type", "behavioral_disagreement",
                             "structure_score", "dependency_overlap"])
            for r in self.conn.execute(
                    """SELECT c.comparison_id, t.function_name, c.output_a_id,
                              c.output_b_id, c.comparison_type,
                              c.behavioral_disagreement, c.structure_score,
                              c.dependency_overlap
                       FROM pairwise_comparison c
                       JOIN model_output a ON c.output_a_id = a.output_id
                       JOIN task t ON a.task_id = t.task_id
                       ORDER BY a.task_id, c.comparison_id"""):
                writer.writerow(list(r))
        return [outputs_path, pairs_path]