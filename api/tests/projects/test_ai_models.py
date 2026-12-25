"""What the code says about the AI models it calls."""

import pytest

from stack_finder.projects import read_project
from stack_finder.shapes import Feature, ProjectSource

from .conftest import Web
from .test_audit import package
from .test_github import need, read


@pytest.mark.parametrize(
    ("line", "feature"),
    [
        ('[{ type: "image_url", image_url: { url } }]', "image_input"),
        ('{"type": "input_image", "image_url": url}', "image_input"),
        ('{"type": "image", "source": {"type": "base64"}}', "image_input"),
        ('types.Part.from_bytes(data=data, mime_type="image/png")', "image_input"),
        ("ask(tools=tools, tool_choice=choice)", "tool_use"),
        ('ask({ tools, toolChoice: "auto" })', "tool_use"),
        ("types.FunctionDeclaration(name=name)", "tool_use"),
        ("model = llm.bind_tools(tools)", "tool_use"),
        ("abstract tools(): OpenAI.ChatCompletionTool[];", "tool_use"),
        ("for (const call of message.tool_calls) {", "tool_use"),
        ("input_schema: { type: 'object', properties: {} },", "tool_use"),
        ('import { generateText, tool } from "ai";', "tool_use"),
        ("stopWhen: stepCountIs(10),", "tool_use"),
    ],
)
async def test_a_need_is_found_in_code(web: Web, line: str, feature: Feature) -> None:
    found = need(await read(web, {"src/ask.py": line}), feature)
    assert found and (found.level, found.source) == ("must", "code")
    assert [(e.path, e.line) for e in found.evidence] == [("src/ask.py", 1)]


@pytest.mark.parametrize(
    ("line", "feature"),
    [
        ('<input type="image" src="go.png">', "image_input"),  # a button
        ('{ type: "image", url: photo }', "image_input"),  # a block in a page editor
        ('ask(tool_choice="none")', "tool_use"),
        ("ask(tool_choice=None)", "tool_use"),
        ("const tools = [hammer, saw]", "tool_use"),
        ("CREATE TABLE mcp_tool_calls (", "tool_use"),
        ('"tool_use" => Status::Running,', "tool_use"),  # reads what another program did
        ('import { generateText } from "ai";', "tool_use"),
        ("inputSchema: { type: 'object' },", "tool_use"),  # offers its own tools to others
        ('images.generate(response_format="b64_json")', "structured_output"),
        ('speech.create({ response_format: "mp3" })', "structured_output"),
        ("def ask(response_format=None):", "structured_output"),
        ("Config(response_schema=None)", "structured_output"),
        ('MODELS = {"small": {"response_schema": True}}', "structured_output"),
        ('ask(response_format={"type": "text"})', "structured_output"),
        ("train(our_model, data)", "no_training"),
    ],
)
async def test_a_look_alike_is_not_a_need(web: Web, line: str, feature: Feature) -> None:
    found = need(await read(web, {"src/ask.py": line}), feature)
    assert found and (found.level, found.source, found.evidence) == ("unknown", "guess", [])


@pytest.mark.parametrize(
    "line",
    [
        "ask(response_format=Answer)",
        'response_format: { type: "json_schema", json_schema }',
        "response_format: zodResponseFormat(schema, 'answer'),",
        # screenshot-to-code: only to cut logos out of a picture, a tool the app can run without.
        "Config(response_schema=Answer)",
        "await generateObject({ model, schema })",
        "llm.with_structured_output(Answer)",
        'ask(response_format={"type": "json_object"})',
        'Config(response_mime_type="application/json")',
    ],
)
async def test_an_answer_in_json_is_only_a_question(web: Web, line: str) -> None:
    found = need(await read(web, {"src/ask.py": line}), "structured_output")
    assert found and (found.level, found.source) == ("unknown", "code")
    assert found.evidence and found.question


@pytest.mark.parametrize(
    "line",
    [
        # nextcrm-app: OpenAI's own helper, in several calls.
        "response_format: zodResponseFormat(schema, 'answer'),",
        "ask(response_format=Answer)",
        'format: { type: "json_schema", name, schema },',
        "const { object } = await generateObject({",
        "llm.with_structured_output(Answer)",
    ],
)
async def test_a_shape_sent_in_two_places_is_a_must(web: Web, line: str) -> None:
    files = {"src/a.ts" if "{" in line or ":" in line else "src/a.py": f"{line}\n\n{line}"}
    found = need(await read(web, files), "structured_output")
    assert found and (found.level, found.source, found.question) == ("must", "code", None)
    assert [e.line for e in found.evidence] == [1, 3]


@pytest.mark.parametrize(
    "files",
    [
        # The app says "JSON", and nothing sets the shape.
        {"src/a.ts": 'response_format: { type: "json_object" },\n' * 4},
        {"src/a.ts": 'response_format: { type: "json_object" },\nzodResponseFormat(schema, "a")'},
        # Also how a web server describes its own answers.
        {"src/a.ts": "response_schema: UserSchema,\nresponse_schema: TeamSchema,"},
        # A home-made helper and its one use, and a type.
        {"src/a.ts": "async function generateObject(x) {\nawait generateObject({ schema })"},
        {"src/a.ts": 'type: "json_schema";\ntype: "json_schema" | "text";'},
        {"src/a.py": "speak(response_format=Sound.MP3)\nspeak(response_format=Sound.WAV)"},
        # Not the app: run by hand, or a check of the model.
        {"scripts/a.ts": "generateObject({ schema })", "src/a.ts": "generateObject({ schema })"},
        {"evals/a.ts": "generateObject({ schema })\ngenerateObject({ schema })"},
    ],
)
async def test_less_than_two_shapes_is_a_question(web: Web, files: dict[str, str]) -> None:
    found = need(await read(web, files), "structured_output")
    assert found and (found.level, found.source) == ("unknown", "code")
    assert found.evidence and found.question


@pytest.mark.parametrize(
    ("files", "used"),
    [
        ({"package.json": package("openai")}, ["openai"]),
        ({"package.json": package("@anthropic-ai/sdk", "@google/genai")}, ["claude", "gemini"]),
        ({"requirements.txt": "mistralai==1.0\n"}, ["mistral"]),
        ({"src/ask.py": 'BASE = "https://api.deepseek.com"'}, ["deepseek"]),
        ({"src/ask.py": 'BASE = "https://api.openai.com.example.com"'}, []),
        ({"package.json": package("openai-mock", "claude-theme")}, []),
    ],
)
async def test_the_models_in_use_are_found(
    web: Web, files: dict[str, str], used: list[str]
) -> None:
    ours = {"openai", "claude", "gemini", "mistral", "deepseek"}
    project = await read(web, files)
    assert sorted(u.product_id for u in project.uses if u.product_id in ours) == used


@pytest.mark.parametrize(
    ("text", "feature", "level"),
    [
        ("It analyzes screenshots.", "image_input", "must"),
        ("It resizes images.", "image_input", "unknown"),
        ("It needs function calling.", "tool_use", "must"),
        ("It needs structured output.", "structured_output", "must"),
        ("The company must never train its models on our data.", "no_training", "must"),
        ("We train staff on our data rules.", "no_training", "unknown"),
    ],
)
async def test_what_a_person_says(text: str, feature: Feature, level: str) -> None:
    found = need(await read_project(ProjectSource(kind="description", text=text)), feature)
    assert found and found.level == level
