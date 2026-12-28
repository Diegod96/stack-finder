"""Errors for the log, without their text. It can hold an address, a key or someone's words."""

import traceback


def broke(error: BaseException) -> str:
    """What kind of error it was, and where in the code."""
    cause = f" from {type(error.__cause__).__name__}" if error.__cause__ else ""
    where = "".join(traceback.format_tb(error.__traceback__)).rstrip()
    return f"{type(error).__name__}{cause}\n{where}"
