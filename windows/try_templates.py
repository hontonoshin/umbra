"""Compile every template once."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engine  # noqa: E402
import templates  # noqa: E402

failed = 0
with tempfile.TemporaryDirectory() as folder:
    for t in templates.ALL:
        result = engine.Compiler().compile(templates.create(t, Path(folder) / t.key))
        print(t.name, "ok" if result.ok else "FAILED", f"{result.seconds:.1f} s", *[n.text for n in result.notes], flush=True)
        failed += not result.ok
sys.exit(failed)
