"""AI models: only price, limits and stated features. Never how good the answers are."""

import re

from .base import About, Clue, Sign, Wanted

ABOUT = About(
    noun="AI model",
    read_first=re.compile(
        r"(?<![a-z])(?:ai|llm|gpt|chat|prompts?|models?|agents?|completions?|embeddings?)(?![a-z])",
        re.I,
    ),
    wanted={
        "image_input": Wanted(
            label="Reads images",
            offers="image input",
            default=Clue(
                "unknown",
                "guess",
                "No image sent to a model was seen.",
                question="Must the model be able to read images?",
            ),
            said=r"(?:image|vision) (?:input|understanding)|reads? (?:images|screenshots|photos)",
            signs=(
                Sign(
                    re.compile(r"""\btype["']?\s*[:=]\s*["'](?:image_url|input_image)["']"""),
                    "The code sends an image to the model.",
                ),
            ),
        ),
        "tool_use": Wanted(
            label="Can call the app's own functions (tools)",
            offers="function calling",
            default=Clue(
                "unknown",
                "guess",
                "No function that a model can call was seen.",
                question="Must the model be able to call functions in the app?",
            ),
            said=r"(?:function|tool)[- ]calling|tool use",
            signs=(
                Sign(
                    re.compile(r"\b(?:tool_choice|toolChoice)\b"),
                    "The code lets the model call its functions.",
                ),
            ),
        ),
        "structured_output": Wanted(
            label="Answers in a fixed JSON shape",
            offers="structured outputs",
            default=Clue(
                "unknown",
                "guess",
                "No fixed shape for the answers was seen.",
                question="Must every answer be JSON in a shape the app sets?",
            ),
            said=r"structured outputs?|json (?:schema|mode)",
            signs=(
                Sign(
                    re.compile(r"\bresponse_format\s*[:=]|\bresponseSchema\b|\bgenerateObject\("),
                    "The code asks for answers in a fixed shape.",
                ),
            ),
        ),
        "no_training": Wanted(
            label="Does not train on what you send",
            offers="no training on your data",
            default=Clue(
                "unknown",
                "guess",
                "The code cannot show what may happen to the data.",
                question="Must the company promise not to train its models on your data?",
            ),
            said=r"(?:not?|never) (?:train|training)(?: \w+){0,3} on (?:our|my|the|this) data",
        ),
    },
    explain="""
Only price, limits and stated features were compared. Never say or hint that one model is \
smarter, better or gives better answers than another, and do not say what a model is good at.
""",
    never_say=re.compile(
        r"\b(?:smart(?:er|est)|outperform\w*|state[- ]of[- ]the[- ]art"
        r"|(?:more|most) (?:capable|accurate|powerful|advanced|intelligent)"
        r"|(?:better|best|higher|highest|good|great|strong|stronger)[- ]"
        r"(?:answers?|quality|models?|results?|reasoning|performance)"
        r"|(?:better|best|good|great|excels?) at)\b",
        re.I,
    ),
)
