from pathlib import Path

total = 0
for path in sorted(Path(".").glob("*.py")):
    lines = [l for l in path.read_text(encoding="utf-8").splitlines()
             if l.strip() and not l.strip().startswith("#")]
    print(f"{path.name}: {len(lines)}")
    total += len(lines)
print("Total:", total)