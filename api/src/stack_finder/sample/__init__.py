"""Two saved reports. `sample` is for tests: its vendors, prices and project are invented.
`demo` is a real run on a real public project, with its real quotes, dates and AI cost."""

import json
from importlib.resources import files

from ..shapes import Decision, Report, SizeName

_folder = files("stack_finder") / "sample"


def sample_report() -> Report:
    return Report.model_validate_json((_folder / "report.json").read_bytes())


def demo_report() -> Report:
    """demo.json is the run's own report, unchanged. Only its id and `recorded` are set here."""
    report = Report.model_validate_json((_folder / "demo.json").read_bytes())
    return report.model_copy(update={"id": "demo", "recorded": True})


def sample_decisions() -> dict[SizeName, Decision]:
    """What rules/ should decide for the sample at each size, worked out separately."""
    saved = json.loads((_folder / "decisions.json").read_bytes())
    return {size: Decision.model_validate(decision) for size, decision in saved.items()}
