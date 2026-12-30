"""Errors for logs and job output, without their text or any line of code. Those can hold an
address, a key or someone's words."""

import traceback


def kind_of(error: BaseException) -> str:
    """Such as `AIError from RateLimitError`."""
    cause = f" from {type(error.__cause__).__name__}" if error.__cause__ else ""
    return f"{type(error).__name__}{cause}"


def broke(error: BaseException) -> str:
    """Its kind, and the way to it through our own code, as module:line."""
    ours = [
        f"{module.removeprefix('stack_finder.')}:{line}"
        for frame, line in traceback.walk_tb(error.__traceback__)
        if (module := str(frame.f_globals.get("__name__"))).startswith("stack_finder.")
    ]
    return " ".join([kind_of(error), "at", " > ".join(ours)] if ours else [kind_of(error)])
