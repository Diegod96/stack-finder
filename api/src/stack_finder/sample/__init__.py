"""A made-up report. The vendors, prices and project are invented; links go to example.com."""

import json
from importlib.resources import files

from ..shapes import Decision, Report, SizeName

_folder = files("stack_finder") / "sample"


def sample_report() -> Report:
    return Report.model_validate_json((_folder / "report.json").read_bytes())


def sample_decisions() -> dict[SizeName, Decision]:
    """What rules/ should decide for the sample at each size, worked out separately."""
    saved = json.loads((_folder / "decisions.json").read_bytes())
    return {size: Decision.model_validate(decision) for size, decision in saved.items()}
