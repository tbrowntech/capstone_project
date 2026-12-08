# task code hereimport json


def load_tasks(conn, path="tasks.json"):
    """Load tasks and their test cases from a JSON file. A task whose
    function_name already exists is skipped. Returns the new task IDs."""
    with open(path, encoding="utf-8") as f:
        tasks = json.load(f)

    new_ids = []
    for t in tasks:
        exists = conn.execute(
            "SELECT 1 FROM task WHERE function_name = ?",
            (t["function_name"],)).fetchone()
        if exists:
            continue
        cur = conn.execute(
            "INSERT INTO task (prompt, function_name) VALUES (?, ?)",
            (t["prompt"], t["function_name"]))
        task_id = cur.lastrowid
        for test in t["tests"]:
            conn.execute(
                """INSERT INTO test_case (task_id, inputs, expected_output)
                   VALUES (?, ?, ?)""",
                (task_id, json.dumps(test["inputs"]),
                 json.dumps(test["expected_output"])))
        new_ids.append(task_id)

    conn.commit()
    return new_ids