import sys
import sqlite3
from datetime import date

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QPushButton, QLabel, QLineEdit, QComboBox, QSpinBox, QPlainTextEdit,
    QFileDialog, QMessageBox, QTabWidget)

from db import get_connection, create_schema
from OutputImporter import OutputImporter, DuplicateOutputError
from Task import load_tasks
from ComparisonScreen import ComparisonScreen

welcomeMsg = "Welcome to the AI Agent Analyzer."
codeMsg = "Paste the generated code here"

class ImportScreen(QWidget):
    def __init__(self, conn):
        super().__init__()
        self.conn = conn
        self.importer = OutputImporter(conn)
        self.setWindowTitle("AI Agent Analyzer")
        self.resize(600, 650)
        self.build_ui()
        self.load_choices()
        self.show_intro()

    def build_ui(self):
        heading = QLabel("Import Model Output")
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading.setStyleSheet("font-size: 18px; font-weight: bold;")

        self.message = QLabel("")
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)

        self.task_box = QComboBox()
        self.model_box = QComboBox()
        self.version_box = QLineEdit()
        self.version_box.setPlaceholderText("Version shown in the chat app")
        self.date_box = QLineEdit(date.today().isoformat())
        self.run_box = QSpinBox()
        self.run_box.setRange(1, 99)

        form = QFormLayout()
        form.addRow("Task", self.task_box)
        form.addRow("Model", self.model_box)
        form.addRow("Version shown", self.version_box)
        form.addRow("Date (YYYY-MM-DD)", self.date_box)
        form.addRow("Run number", self.run_box)

        self.code_box = QPlainTextEdit()
        self.code_box.setPlaceholderText(codeMsg)

        upload_button = QPushButton("Upload File")
        upload_button.clicked.connect(self.upload_file)
        import_button = QPushButton("Import")
        import_button.clicked.connect(self.import_output)
        clear_button = QPushButton("Clear")
        clear_button.clicked.connect(self.clear)

        button_row = QHBoxLayout()
        button_row.addStretch()
        for button in (upload_button, import_button, clear_button):
            button.setFixedWidth(125)
            button_row.addWidget(button)
        button_row.addStretch()

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(self.message)
        layout.addLayout(form)
        layout.addWidget(QLabel("Paste or upload the generated code:"))
        layout.addWidget(self.code_box)
        layout.addLayout(button_row)

    def load_choices(self):
        for row in self.conn.execute(
                "SELECT task_id, function_name FROM task ORDER BY task_id"):
            self.task_box.addItem(row["function_name"], row["task_id"])
        for row in self.conn.execute(
                "SELECT name FROM ai_model ORDER BY model_id"):
            self.model_box.addItem(row["name"])
        self.task_box.currentIndexChanged.connect(self.suggest_run_number)
        self.model_box.currentIndexChanged.connect(self.suggest_run_number)
        self.suggest_run_number()

    def suggest_run_number(self):
        """Fill in the next unused run number for the chosen task and model."""
        task_id = self.task_box.currentData()
        model = self.model_box.currentText()
        if task_id is None or not model:
            return
        row = self.conn.execute(
            """SELECT COALESCE(MAX(o.run_number), 0) + 1 AS next_run
               FROM model_output o JOIN ai_model m ON o.model_id = m.model_id
               WHERE o.task_id = ? AND m.name = ?""", (task_id, model)).fetchone()
        self.run_box.setValue(min(row["next_run"], self.run_box.maximum()))

    def show_intro(self):
        self.message.setStyleSheet("")
        self.message.setText(welcomeMsg)

    def show_error(self, text):
        self.message.setStyleSheet("color: #d32f2f;")
        self.message.setText(text)

    def clear(self):
        self.code_box.clear()
        self.show_intro()

    def upload_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select a code file", "",
            "Python files (*.py);;Text files (*.txt);;All files (*)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                self.code_box.setPlainText(f.read())
        except (OSError, UnicodeDecodeError):
            self.show_error("The file could not be read. Paste the code instead.")

    def import_output(self, replace=False):
        task_name = self.task_box.currentText()
        model = self.model_box.currentText()
        run_number = self.run_box.value()
        try:
            self.importer.import_output(
                self.task_box.currentData(), model, self.version_box.text(),
                self.date_box.text(), run_number, self.code_box.toPlainText(),
                replace=replace)
        except DuplicateOutputError:
            answer = QMessageBox.question(
                self, "Output already exists",
                f"{model} run {run_number} already exists for this task.\n"
                "Do you want to replace it?", 
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if answer == QMessageBox.StandardButton.Yes:
                self.import_output(replace=True)
            return
        except ValueError as e:
            self.show_error(str(e))
            return
        except sqlite3.OperationalError as e:
            answer = QMessageBox.critical(
                self, "Database error",
                f"The database is unavailable ({e}). Try again?",
                QMessageBox.StandardButton.Retry | QMessageBox.StandardButton.Cancel)
            if answer == QMessageBox.StandardButton.Retry:
                self.import_output(replace)
            else:
                self.show_error("Nothing was saved.")
            return

        self.message.setStyleSheet("")
        self.message.setText(f"Saved: {model} run {run_number} for {task_name}.")
        self.code_box.clear()
        self.suggest_run_number()


def build_window(conn):
    """Create the main window with an Import tab and a Compare tab."""
    tabs = QTabWidget()
    tabs.setWindowTitle("AI Agent Analyzer")
    tabs.resize(700, 800)
    comparison = ComparisonScreen(conn)
    tabs.addTab(ImportScreen(conn), "Import")
    tabs.addTab(comparison, "Compare")
    tabs.currentChanged.connect(
        lambda index: comparison.refresh() if index == 1 else None)
    return tabs


def main():
    app = QApplication(sys.argv)
    conn = get_connection()
    create_schema(conn)
    try:
        load_tasks(conn, "tasks.json")
    except FileNotFoundError:
        QMessageBox.warning(None, "Tasks missing",
                            "tasks.json was not found in the project folder.")
    window = build_window(conn)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()