"""AI models: only price, limits and stated features. Never how good the answers are."""

import re

from .base import About, Clue, Generic, Sign, Wanted

# Company news is not about the models a developer pays for.
_FOR_DEVELOPERS = re.compile(r"\b(?:api|tokens?|models?|llms?|sdk|pricing|prompts?)\b", re.I)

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
            said=r"(?:image|vision) (?:input|understanding)"
            r"|(?:reads?|analy[sz]es?|understands?|describes?) (?:\w+ )?"
            r"(?:images?|screenshots?|photos?|pictures?)",
            signs=(
                Sign(
                    re.compile(r"""\btype["']?\s*[:=]\s*["'](?:image_url|input_image)["']"""),
                    "The code sends an image to the model.",
                ),
                Sign(
                    re.compile(
                        r"""\btype["']?\s*:\s*["']image["']\s*,\s*["']?(?:source|image)["']?\s*:"""
                        r"""|\bPart\.from_bytes\([^)]*["']image/"""
                    ),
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
                    re.compile(
                        r"""\b(?:tool_choice|toolChoice)\b(?!["']?\s*[:=]\s*(?:["']none\b|None\b|null\b))"""
                        r"""|\bFunctionDeclaration\(|\bfunction_?[dD]eclarations["']?\s*[:=]"""
                        r"""|\.bind_?[tT]ools\("""
                    ),
                    "The code lets the model call its functions.",
                ),
                Sign(
                    # OpenAI, Anthropic and the AI SDK, in that order.
                    re.compile(
                        r"""\bChatCompletionTool(?:Param|UnionParam)?\b|\.tool_calls\b"""
                        r"""|\binput_schema["']?\s*:\s*\{\s*["']?type\b"""
                        r"""|^import\s*\{[^}]*\btool\b[^}]*\}\s*from\s*["']ai["']"""
                        r"""|\bstepCountIs\("""
                    ),
                    "The code gives the model functions to call.",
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
                # One call may be an extra that the app can do without. Two that send a shape are
                # taken as how it works. `json_object` sends no shape, so it is never a must, and
                # `response_schema` is also how web servers describe their own answers.
                Sign(
                    re.compile(
                        r"""\b(?:response_format|text_format)=(?!None\b)[A-Z]\w*[a-z]\w*\s*(?:[,)]|$)"""
                        r"""|\btype["']?\s*:\s*["']json_schema["'](?!\s*[;|])"""
                        r"""|(?<!function )(?<!def )\b(?:generateObject|streamObject"""
                        r"""|zodResponseFormat|zodTextFormat|with_structured_output"""
                        r"""|withStructuredOutput|Output\.object)\("""
                    ),
                    "The code sets the shape of the model's answer in more than one place.",
                    places=2,
                ),
                # An image or sound also has a `response_format`, such as "b64_json".
                Sign(
                    re.compile(
                        r"""\b(?:response_format|text_format)=(?!None\b)[A-Z]\w+"""
                        r"""|\btype["']?\s*:\s*["']json_(?:schema|object)["']"""
                        r"""|\b(?:response_schema|response_?[jJ]son_?[sS]chema)["']?\s*[:=]"""
                        r"""(?!\s*(?:None|null|undefined|[Tt]rue|[Ff]alse)\b)"""
                        r"""|\bresponse_?[mM]ime_?[tT]ype["']?\s*[:=]\s*["']application/json"""
                        r"""|\b(?:generateObject|streamObject|zodResponseFormat|zodTextFormat"""
                        r"""|with_structured_output|withStructuredOutput|Output\.object)\("""
                    ),
                    "The code asks for JSON in at least one place.",
                    level="unknown",
                    question="Must the model be able to answer in a JSON shape the app sets?",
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
            said=r"(?:not?|never|don't|doesn't|won't) (?:train|training)(?: \w+){0,3} on "
            r"(?:our|my|the|this)(?: \w+)? data",
        ),
    },
    used_packages={
        **dict.fromkeys(
            "openai @ai-sdk/openai @langchain/openai langchain-openai github.com/openai/openai-go "
            "github.com/sashabaranov/go-openai ruby-openai".split(),
            "openai",
        ),
        **dict.fromkeys(
            "anthropic @anthropic-ai/sdk @ai-sdk/anthropic @langchain/anthropic "
            "langchain-anthropic github.com/anthropics/anthropic-sdk-go".split(),
            "claude",
        ),
        **dict.fromkeys(
            "google-genai google-generativeai @google/genai @google/generative-ai @ai-sdk/google "
            "@langchain/google-genai langchain-google-genai google.golang.org/genai".split(),
            "gemini",
        ),
        **dict.fromkeys(
            "mistralai @mistralai/mistralai @ai-sdk/mistral @langchain/mistralai "
            "langchain-mistralai".split(),
            "mistral",
        ),
        **dict.fromkeys(
            "@ai-sdk/deepseek @langchain/deepseek langchain-deepseek".split(), "deepseek"
        ),
    },
    used_code={
        "openai": re.compile(r"\bapi\.openai\.com(?![\w-]|\.\w)"),
        "claude": re.compile(r"\bapi\.anthropic\.com(?![\w-]|\.\w)"),
        "gemini": re.compile(r"\bgenerativelanguage\.googleapis\.com(?![\w-]|\.\w)"),
        "mistral": re.compile(r"\bapi\.(?:eu\.|us\.)?mistral\.ai(?![\w-]|\.\w)"),
        "deepseek": re.compile(r"\bapi\.deepseek\.com(?![\w-]|\.\w)"),
    },
    generic={
        "openai": Generic("OpenAI API", ("developers.openai.com",), _FOR_DEVELOPERS),
        "claude": Generic("Claude API", ("platform.claude.com",), _FOR_DEVELOPERS),
        "gemini": Generic("Gemini API", ("ai.google.dev",), _FOR_DEVELOPERS),
        "mistral": Generic("Mistral API", ("mistral.ai",), _FOR_DEVELOPERS),
        "deepseek": Generic("DeepSeek API", ("deepseek.com",), _FOR_DEVELOPERS),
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
