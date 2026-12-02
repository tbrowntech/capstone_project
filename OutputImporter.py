import random
import sqlite3
from datetime import datetime

LABELS = ["ChatGPT", "Claude", "Gemini"]

class DuplicateOutputError(Exception):
    """Raised when an output with the same task_id, model_id, and run_number already exists."""
    pass

