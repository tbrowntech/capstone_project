import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QFileDialog, QHBoxLayout,
    QHeaderView, QLabel, QPlainTextEdit, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget)

from AnalysisEngine import AnalysisEngine
from ReportGenerator import ReportGenerator

SOLUTION_COLUMNS = ["Label", "Run", "Tests Passed", "Consensus Deviation", "Flagged"]
PAIR_COLUMNS = ["Pair Type", "Pairs", "Behavioral", "Structure", "Dependency"]


def fmt(value):
    return "-" if value is None else f"{value:.2f}"


class ComparisonScreen(QWidget):
    def __init__(self, conn):
        super().__init__()
        self.conn = conn
        self.engine = AnalysisEngine(conn)
        self.report = ReportGenerator(conn)
        self.build_ui()
        self.refresh()

    def build_ui(self):
        heading = QLabel("Comparison View")
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading.setStyleSheet("font-size: 18px; font-weight: bold;")

        self.task_box = QComboBox()
        self.task_box.currentIndexChanged.connect(self.show_task)
        run_button = QPushButton("Run Analysis")
        run_button.clicked.connect(self.run_analysis)

        top_row = QHBoxLayout()
        top_row.addWidget(QLabel("Task"))
        top_row.addWidget(self.task_box)
        top_row.addStretch()
        top_row.addWidget(run_button)

        self.message = QLabel("")
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)

        self.solutions_table = self.make_table(SOLUTION_COLUMNS)
        self.pairs_table = self.make_table(PAIR_COLUMNS)
        self.pairs_table.setSelectionMode(
            QAbstractItemView.SelectionMode.NoSelection)

        flag_button = QPushButton("Flag Selected")
        flag_button.clicked.connect(self.flag_selected)
        stats_button = QPushButton("Run Statistical Tests")
        stats_button.clicked.connect(self.run_statistics)
        export_button = QPushButton("Export Results")
        export_button.clicked.connect(self.export_results)

        button_row = QHBoxLayout()
        button_row.addStretch()
        for button in (flag_button, stats_button, export_button):
            button.setFixedWidth(160)
            button_row.addWidget(button)
        button_row.addStretch()

        self.stats_box = QPlainTextEdit()
        self.stats_box.setReadOnly(True)
        self.stats_box.setPlaceholderText("Statistical test results appear here.")

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addLayout(top_row)
        layout.addWidget(self.message)
        layout.addWidget(QLabel("Solutions"))
        layout.addWidget(self.solutions_table)
        layout.addWidget(QLabel("Pair scores"))
        layout.addWidget(self.pairs_table)
        layout.addLayout(button_row)
        layout.addWidget(self.stats_box)

    @staticmethod
    def make_table(columns):
        table = QTableWidget(0, len(columns))
        table.setHorizontalHeaderLabels(columns)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        return table

    def refresh(self):
        """Reload the task list and the tables. Called when the tab is opened."""
        current = self.task_box.currentData()
        self.task_box.blockSignals(True)
        self.task_box.clear()
        for row in self.conn.execute(
                "SELECT task_id, function_name FROM task ORDER BY task_id"):
            self.task_box.addItem(row["function_name"], row["task_id"])
        index = self.task_box.findData(current)
        self.task_box.setCurrentIndex(max(index, 0))
        self.task_box.blockSignals(False)
        self.show_task()

    def show_info(self, text):
        self.message.setStyleSheet("")
        self.message.setText(text)

    def show_error(self, text):
        self.message.setStyleSheet("color: #d32f2f;")
        self.message.setText(text)

    def show_task(self):
        task_id = self.task_box.currentData()
        self.solutions_table.setRowCount(0)
        self.pairs_table.setRowCount(0)
        if task_id is None:
            return
        view = self.report.build_comparison_view(task_id)

        for s in view["solutions"]:
            row = self.solutions_table.rowCount()
            self.solutions_table.insertRow(row)
            passed = ("Not run" if s["tests_run"] is None
                      else f"{s['tests_passed']} / {s['tests_run']}")
            cells = [s["label"], str(s["run_number"]), passed,
                     fmt(s["consensus_deviation"]), "Yes" if s["flagged"] else ""]
            for column, text in enumerate(cells):
                self.solutions_table.setItem(row, column, QTableWidgetItem(text))
            self.solutions_table.item(row, 0).setData(
                Qt.ItemDataRole.UserRole, s["output_id"])

        for p in view["pair_summary"]:
            row = self.pairs_table.rowCount()
            self.pairs_table.insertRow(row)
            cells = [p["comparison_type"], str(p["pairs"]), fmt(p["behavioral"]),
                     fmt(p["structure"]), fmt(p["dependency"])]
            for column, text in enumerate(cells):
                self.pairs_table.setItem(row, column, QTableWidgetItem(text))

    def run_analysis(self):
        self.show_info("Running analysis...")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            summary = self.engine.run_analysis()
        except ValueError as e:
            self.show_error(str(e))
            return
        except sqlite3.OperationalError as e:
            self.show_error(f"The database is unavailable ({e}). "
                            "Results were not saved.")
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.show_task()
        self.show_info(
            f"Analysis complete: {summary['outputs']} outputs, "
            f"{summary['within']} within-model and {summary['cross']} "
            "cross-model pairs.")

    def flag_selected(self):
        row = self.solutions_table.currentRow()
        if row < 0:
            self.show_error("Select a solution first.")
            return
        output_id = self.solutions_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        already = self.solutions_table.item(row, 4).text() == "Yes"
        self.report.flag_for_review(output_id, not already)
        self.show_task()
        self.show_info("Flag removed." if already else "Solution flagged for review.")

    def run_statistics(self):
        self.show_info("Running statistical tests...")
        QApplication.processEvents()
        try:
            self.stats_box.setPlainText(self.report.run_statistical_tests())
        except ValueError as e:
            self.show_error(str(e))
            return
        self.show_info("Statistical tests complete.")

    def export_results(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Choose a folder for the results")
        if not folder:
            return
        try:
            paths = self.report.export_results(folder)
        except OSError as e:
            self.show_error(f"The results could not be saved ({e}).")
            return
        self.show_info(f"Saved {len(paths)} files to {folder}.")