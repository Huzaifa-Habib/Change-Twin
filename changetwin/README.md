# changetwin (Python package)

**Purpose.** The ChangeTwin engine: input and inventory (M1), Batfish verification (M2), coverage gate (M3)
and failure ranking (M4). The engine modules arrive in Phase 2.

**What is here in Phase 0**
- `__init__.py`: package docstring and `__version__`.
- `errors.py`: `ChangeTwinError` and its subclasses `SchemaError`, `GoldenFileError`, `UploadRejectedError`.
- `golden.py`: the golden regression checker used by `nox -s regression` and `nox -s update-golden`.
  Public functions: `load_golden_dir`, `load_golden_case`, `summary_line`, `format_change_line`,
  `record_golden_change`, `main`.
- `schema.py` arrives in task 6: Pydantic models for the four data formats.

**Example**
```python
from pathlib import Path
from changetwin.golden import load_golden_dir, summary_line

cases = load_golden_dir(Path("tests/golden"))
summary_line(cases, Path("tests/golden"))
# 'regression: 0 golden cases (tests/golden has no case files yet)'
```
Command line: `uv run python -m changetwin.golden check tests/golden`.
