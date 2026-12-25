# AI model facts audit

This is the check from **before** the fixes. For the check after them, see [accuracy.md](../accuracy.md).

## Totals

| Facts | Right | Wrong | Wrongly unknown | Could not check |
|---|---|---|---|---|
| 89 | 88 | 0 | 1 | 0 |

Checked on 2026-12-24.

- Wrong facts marked verified: 0
- Facts we show as unknown: 2 (one is right, one is wrongly unknown)
- Sound picks: 0 of 2

**Every price and limit we show is right. Both picks are still wrong, because we left out a cheaper model from a vendor we already list.** Mistral's Ministral 3 (3B) costs $1.20 a month at side project size and has every feature these projects need. We picked Mistral 5 Nano at $1.65.

## Causes, and what I would change

| # | Cause | What it explains | What I would change |
|---|---|---|---|
| 1 | The list leaves out Ministral 3 (3B) | Both picks | Add Ministral 3 (3B) to `prices/lists/ai_models.toml`. Consider the 8B ($1.80) and 14B ($2.40) too |
| 2 | DeepSeek's API reference was not read. Our note says its pages disagree, and they do not | Row 19 | Set `structured_output` to yes for both models, with the quote below and the note "Only in the Responses API" |
| 3 | A preview model is treated like any other | Both picks, and the summary | Add notes to both Mistral 5 models with Mistral's limits on them (see [Mistral's preview models](#mistrals-preview-models)). The captain should decide if a preview model may be the pick |
| 4 | "What would change it" tests amounts, never open questions | Both runs | Say when answering an open question would change the pick. Here, a yes to "Must the company promise not to train its models on your data?" does |
| 5 | A long-prompt plan is also listed when prompts are short | GPT-6 Luna, long prompts shows $3.50 for 16,000-token prompts that OpenAI bills at $2.00. The same goes for the other three long plans | Hide a long-prompt plan when the longest prompt fits the short one |
| 6 | Any `response_schema` in the code makes the JSON need a must | screenshot-to-code | Make it "nice" or ask, when only one optional feature uses it |
| 7 | The AI is given the project summary with finds for every category | sqlchat's text about Postgres and a Dockerfile | Send only finds for the category being explained |
| 8 | A failed story search is only written to the log | Claude's missing stories in sqlchat | Say on the page which searches failed |
| 9 | Some notes leave something out | Rows 29, 33, 39, 45 and 74 | See [Notes that are incomplete](#notes-that-are-incomplete) |

## Problems

| ID | Tool and plans | Fact | Our value | Vendor's value | Quote | Link | Date | Result | Cause |
|---|---|---|---|---|---|---|---|---|---|
| 19 | deepseek: deepseek-flash, deepseek-v4-pro | `feature.structured_output` | unknown | yes, in the Responses API | `{"type": "json_schema", "name": ..., "schema": ...} for structured output conforming to the given JSON Schema.` | [page](https://api-docs.deepseek.com/api/create-response.md) | 2026-12-24 | wrongly unknown | We did not read this page. It names both models: `Use deepseek-flash or deepseek-v4-pro.` Our note says no page names a schema, which is untrue. The two APIs differ: Chat Completions takes only `text` or `json_object`. |

With row 19 fixed, DeepSeek Flash also passes every must for screenshot-to-code. It costs $5.40 there, so no pick changes.

### Notes that are incomplete

These values are right, so the rows count as right. The notes need more.

- **Row 45, Gemini Helium.** The Hydrogen note (row 39) says writing to the cache costs extra from 12 January 2027. The Helium note does not, so Helium looks cheaper. Google says it of [all Gemini 4 models](https://ai.google.dev/gemini-api/docs/caching#gemini-4-caching-pricing-changes) and lists Helium [under Gemini 4](https://ai.google.dev/gemini-api/docs/models).
- **Row 74, GPT-6.2 Sol.** The Terra note says tools work only in the Responses API. The same is true of Sol, with no note: `GPT-6.2 Astra and GPT-6.2 Sol support Chat Completions, but tool calling requires Responses.` ([page](https://developers.openai.com/api/docs/guides/latest-model/gpt-6.2-astra.md))
- **Rows 29, 33, 39 and 45, Gemini's free tier.** We say Google uses what you send there. In the European Economic Area, Switzerland and the UK, [Google's terms](https://ai.google.dev/gemini-api/terms) apply the paid data rules to free use too. They also say an app offered to users there may use only the paid service.

### What we read for the unknowns

- **Row 18, does DeepSeek train on API data: right as unknown.** I read the [platform terms](https://cdn.deepseek.com/policies/en-US/deepseek-open-platform-terms-of-service.html), the [privacy policy](https://cdn.deepseek.com/policies/en-US/deepseek-privacy-policy.html), the [training methods page](https://cdn.deepseek.com/policies/en-US/model-algorithm-disclosure.html), the [V4.1 training data summary](https://cdn.deepseek.com/policies/DeepSeek-V4.1-public-summary-of-training-content.pdf), the price page and the API FAQ. They say user input can be used for training, with a right to opt out. None says if that covers the API.
- **Row 19: wrongly unknown.** See above.

## Project needs

I read the code before looking at the needs we found.

| Project | Need | We said | The code says | File and line | Result |
|---|---|---|---|---|---|
| sqlchat | Reads images | unknown | Sends chat messages as text only. No image code | [chat.ts#L18](https://github.com/sqlchat/sqlchat/blob/b8e64f79fd4290d743c74aafbf3c1bf5ad7e2403/src/pages/api/chat.ts#L18) | right |
| sqlchat | Calls the app's functions | unknown | The request has no tools | [chat.ts#L18](https://github.com/sqlchat/sqlchat/blob/b8e64f79fd4290d743c74aafbf3c1bf5ad7e2403/src/pages/api/chat.ts#L18) | right |
| sqlchat | Fixed JSON shape | unknown | The request sets no format, and the answer is streamed as text | [chat.ts#L18](https://github.com/sqlchat/sqlchat/blob/b8e64f79fd4290d743c74aafbf3c1bf5ad7e2403/src/pages/api/chat.ts#L18) | right |
| sqlchat | Does not train | unknown | Code cannot say. Its privacy page says it sends the user's database schema to the model's vendor, so the question matters here | [privacy.md#L10](https://github.com/sqlchat/sqlchat/blob/b8e64f79fd4290d743c74aafbf3c1bf5ad7e2403/public/privacy.md#L10) | right |
| screenshot-to-code | Reads images | must | Sends the screenshot to the model | [openai.py#L109](https://github.com/abi/screenshot-to-code/blob/f2e5bbdd1dd5d93c259548d9bccf54e2a5f06a30/backend/agent/providers/openai.py#L109) | right |
| screenshot-to-code | Calls the app's functions | must | The agent works through tools | [openai.py#L528](https://github.com/abi/screenshot-to-code/blob/f2e5bbdd1dd5d93c259548d9bccf54e2a5f06a30/backend/agent/providers/openai.py#L528) | right |
| screenshot-to-code | Fixed JSON shape | must | Used once, to cut logos out of the screenshot with Gemini. That tool is offered only when there is a Gemini key, and the app runs without one | [asset_extraction.py#L282](https://github.com/abi/screenshot-to-code/blob/f2e5bbdd1dd5d93c259548d9bccf54e2a5f06a30/backend/asset_extraction.py#L282), [factory.py#L36](https://github.com/abi/screenshot-to-code/blob/f2e5bbdd1dd5d93c259548d9bccf54e2a5f06a30/backend/agent/providers/factory.py#L36) | too strong: nice, not must. No pick changes |
| screenshot-to-code | Does not train | unknown | Code cannot say | none | right |

- **Tools already used: right.** sqlchat calls OpenAI. screenshot-to-code uses OpenAI, Claude and Gemini.
- **Missed needs:** none that we have a name for. screenshot-to-code also has an optional video mode, which needs Gemini. We have no video need.
- **Commit:** sqlchat was read at `b8e64f7`, one commit newer than planned. That commit swaps retired OpenAI model names and fixes a repeated question in the chat history. It changes no need.

## Picks

Both projects got the same answer: Mistral 5 Nano, with GPT-6 Luna second.

**Our sums are right.** They use 1, 10 and 200 million tokens in, and 0.2, 2 and 40 million out.

| Model | Price in / out | Demo | Side project | Launch |
|---|---|---|---|---|
| Mistral 5 Nano (our pick) | $0.105 / $0.30 | 0.105 + 0.06 = $0.165 | 1.05 + 0.60 = $1.65 | 21 + 12 = $33 |
| GPT-6 Luna (our runner-up) | $0.10 / $0.50 | 0.10 + 0.10 = $0.20 | 1 + 1 = $2.00 | 20 + 20 = $40 |
| **Ministral 3 (3B), left out** | $0.10 / $0.10 | 0.10 + 0.02 = **$0.12** | 1 + 0.20 = **$1.20** | 20 + 4 = **$24** |

Claude Haiku 5.5 also costs $2.00. Luna is second because its price holds for longer prompts (272,000 tokens against 100,000), which is right by our rules.

**Ministral 3 (3B)** is cheaper than Nano for any mix of tokens, as both its prices are lower. It is a finished model, not a preview.
- Its [model page](https://docs.mistral.ai/models/ministral-3-3b-25-12) says `GA`, $0.1 in, $0.1 out, and a 256K context window. The [price page](https://mistral.ai/pricing/api/) has the same prices.
- Its column in the [features table](https://docs.mistral.ai/inference/model-features) says Yes for image input, function calling and structured outputs.
- Training can be turned off, as for Mistral Large 4.

I compared price, limits and stated features only.

### sqlchat/sqlchat: not sound

- The sum is right, but a cheaper model that fits was left out.
- **Why it was picked:** the cost sentence is true. The next one is not useful: "The project's code shows Postgres use and a Dockerfile" has nothing to do with an AI model.
- **Setup tip:** true. [Regional use costs 10% more](https://docs.mistral.ai/inference/regional-inference) and [tax is extra](https://legal.mistral.ai/terms/commercial-terms-of-service). It is not the most important tip. This app sends people's database schemas, and Mistral may train on what a preview model gets. The summary says so only as "Does not train on what you send" is not offered.
- **Stories:** the nine shown are about OpenAI, Gemini and Mistral. Some are old, such as "OpenAI API" from 2020.

### abi/screenshot-to-code: not sound

- The sum is right, but a cheaper model that fits was left out.
- **Why it was picked:** true for the needs we found, though one of the three musts is too strong.
- **Setup tip:** true and useful. Its link goes to the model page, which proves only that Nano is a preview. The training rule is in section 4.3 of the [terms](https://legal.mistral.ai/terms/commercial-terms-of-service).
- **Stories:** the twelve shown are about OpenAI, Claude, Gemini and Mistral.

### What would change it

Both runs have no flip, and for amounts that is right. Nano and Luna cost the same only when an app sends 40 times more than it gets back. No single amount in its likely range reaches that at any size.

But one answer does change the pick. If the company must not train on the data, Nano is out and Luna wins at $2.00. With Ministral 3 (3B) in the list, it would win both ways.

## The captain's questions

### Mistral's preview models

Yes, Mistral limits them. This covers Mistral 5 Nano and Mistral 5 Flash.

- **Use:** section 4.3 of the [terms](https://legal.mistral.ai/terms/commercial-terms-of-service) offers them "for testing purposes" and says they "are restricted to professional use only".
- **Data:** Mistral may train on it. Neither the opt-out nor zero data retention applies.
- **How long they stay:** the [lifecycle policy](https://docs.mistral.ai/inference/model-lifecycle) says they "Have no guaranteed path to General Availability, and may be retired before reaching it", with 1 month's notice. A finished model gets 6 months. They can also change without notice.

We show the training rule, and the price note says "A preview model". We show none of the rest.

### Mistral Large 4 and training

The value is right, and so is the note. By default Mistral may train on API data. Once the switch is off, section 4.2 of its terms promises not to. OpenAI and Claude promise it with no switch, so the note must stay easy to see.

### DeepSeek's two prices

We bill the busy-hour price for every token, so the bill is the most it can be. Busy hours are 35 of the 168 hours in a week.

| Side project | All busy | All off-peak | Spread evenly over the week |
|---|---|---|---|
| DeepSeek Flash | $5.40 | $2.70 | about $3.26 |
| DeepSeek V4 Pro | $21.12 | $10.56 | about $12.76 |

Even at the lowest, Flash costs more than Nano, Luna and Haiku, so no pick changes. Our order of tools can: spread evenly, Flash costs less than Mistral 5 Flash ($3.30), and we list it after.

### Price for the longest prompt

It is right for every model.

- **OpenAI:** the price rises above 272,000 tokens, for the whole request. We have a separate plan for that.
- **Claude Haiku 5.5:** it rises above 100,000 tokens. We have a separate plan.
- **Claude Sonnet and Opus 5.6:** one price for all prompts: `A 900k-token request is billed at the same per-token rate as a 9k-token request.` ([page](https://platform.claude.com/docs/en/about-claude/pricing))
- **Gemini, Mistral and DeepSeek:** their price tables show one price for these models at any length.

### Missing stories

- **Claude in sqlchat: a failed search, not an empty one.** A search that works is kept for 24 hours even when it finds nothing. If sqlchat's had worked and found nothing, screenshot-to-code would have shown nothing for Claude 23 seconds later. It showed three. The page should say when a search failed.
- **DeepSeek in both runs: probably failed too.** The same Hacker News search gave me many titles our filter should accept, such as "DeepSeek API Pricing Update". The saved runs do not record why, so I could not prove it.

## All facts

Quotes from a table give the row's name, then the cell in that model's column. Where a fact has several quotes, "..." joins them. Long ones show only the first.

| ID | Tool and plans | Fact | Our value | Vendor's value | Quote | Link | Date | Result |
|---|---|---|---|---|---|---|---|---|
| 1 | claude: haiku-5-5, haiku-5-5-long, opus-5-6, sonnet-5-6 | `feature.image_input` | yes | yes | `All current models support text and image input, text output, multilingual capabilities, and tool use.` | [page](https://platform.claude.com/docs/en/about-claude/models/overview) | 2026-12-24 | right |
| 2 | claude: haiku-5-5, haiku-5-5-long, opus-5-6, sonnet-5-6 | `feature.no_training` | yes | yes | `By default, we will not use your inputs or outputs from our commercial products (e.g. Claude for Work, Anthropic API, Claude Gov, etc.) to train our models.` | [page](https://privacy.claude.com/en/articles/7996868-is-my-data-used-for-model-training) | 2026-12-24 | right |
| 3 | claude: haiku-5-5, haiku-5-5-long, opus-5-6, sonnet-5-6 | `feature.structured_output` | yes | yes | `Structured outputs are available on every model ... Claude returns JSON that follows your schema in the response’s text content block.` | [page](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) | 2026-12-24 | right |
| 4 | claude: haiku-5-5, haiku-5-5-long, opus-5-6, sonnet-5-6 | `feature.tool_use` | yes | yes | `All current models support text and image input, text output, multilingual capabilities, and tool use.` | [page](https://platform.claude.com/docs/en/about-claude/models/overview) | 2026-12-24 | right |
| 5 | claude: haiku-5-5 | `limit.prompt_ktok` | 100 thousand tokens | 100 thousand tokens | `Claude Haiku 5.5 (for prompts up to 100,000 tokens)` | [page](https://platform.claude.com/docs/en/about-claude/pricing) | 2026-12-24 | right |
| 6 | claude: haiku-5-5 | `price.input` | $0.1 per million tokens | $0.1 per million tokens | `Claude Haiku 5.5 (for prompts up to 100,000 tokens) \| $0.10 / MTok \| $0.125 / MTok \| $0.20 / MTok \| $0.01 / MTok \| $0.50 / MTok ... Model \| Base input tokens \| 5m cache writes \| 1h cache writes \| Cache hits and refreshes \| Output tokens ... MTok: Million tokens.` | [page](https://platform.claude.com/docs/en/about-claude/pricing) | 2026-12-24 | right |
| 7 | claude: haiku-5-5 | `price.output` | $0.5 per million tokens | $0.5 per million tokens | `Claude Haiku 5.5 (for prompts up to 100,000 tokens) \| $0.10 / MTok \| $0.125 / MTok \| $0.20 / MTok \| $0.01 / MTok \| $0.50 / MTok ... Model \| Base input tokens \| 5m cache writes \| 1h cache writes \| Cache hits and refreshes \| Output tokens ... MTok: Million tokens.` | [page](https://platform.claude.com/docs/en/about-claude/pricing) | 2026-12-24 | right |
| 8 | claude: haiku-5-5-long | `limit.prompt_ktok` | 1000 thousand tokens | 1000 thousand tokens | `Context window 1M tokens` | [page](https://platform.claude.com/docs/en/about-claude/models/overview) | 2026-12-24 | right |
| 9 | claude: haiku-5-5-long | `price.input` | $0.5 per million tokens | $0.5 per million tokens | `Claude Haiku 5.5 (for prompts over 100,000 tokens) \| $0.50 / MTok \| $0.625 / MTok \| $1 / MTok \| $0.05 / MTok \| $2.50 / MTok ... Model \| Base input tokens \| 5m cache writes \| 1h cache writes \| Cache hits and refreshes \| Output tokens ... MTok: Million tokens.` | [page](https://platform.claude.com/docs/en/about-claude/pricing) | 2026-12-24 | right |
| 10 | claude: haiku-5-5-long | `price.output` | $2.5 per million tokens | $2.5 per million tokens | `Claude Haiku 5.5 (for prompts over 100,000 tokens) \| $0.50 / MTok \| $0.625 / MTok \| $1 / MTok \| $0.05 / MTok \| $2.50 / MTok ... Model \| Base input tokens \| 5m cache writes \| 1h cache writes \| Cache hits and refreshes \| Output tokens ... MTok: Million tokens.` | [page](https://platform.claude.com/docs/en/about-claude/pricing) | 2026-12-24 | right |
| 11 | claude: opus-5-6 | `limit.prompt_ktok` | 1000 thousand tokens | 1000 thousand tokens | `Context window 1M tokens` | [page](https://platform.claude.com/docs/en/about-claude/models/overview) | 2026-12-24 | right |
| 12 | claude: opus-5-6 | `price.input` | $4 per million tokens | $4 per million tokens | `Pricing $4 / input MTok, $20 / output MTok` | [page](https://platform.claude.com/docs/en/about-claude/models/overview) | 2026-12-24 | right |
| 13 | claude: opus-5-6 | `price.output` | $20 per million tokens | $20 per million tokens | `Pricing $4 / input MTok, $20 / output MTok` | [page](https://platform.claude.com/docs/en/about-claude/models/overview) | 2026-12-24 | right |
| 14 | claude: sonnet-5-6 | `limit.prompt_ktok` | 1000 thousand tokens | 1000 thousand tokens | `Context window 1M tokens` | [page](https://platform.claude.com/docs/en/about-claude/models/overview) | 2026-12-24 | right |
| 15 | claude: sonnet-5-6 | `price.input` | $2 per million tokens | $2 per million tokens | `Pricing $2 / input MTok, $10 / output MTok` | [page](https://platform.claude.com/docs/en/about-claude/models/overview) | 2026-12-24 | right |
| 16 | claude: sonnet-5-6 | `price.output` | $10 per million tokens | $10 per million tokens | `Pricing $2 / input MTok, $10 / output MTok` | [page](https://platform.claude.com/docs/en/about-claude/models/overview) | 2026-12-24 | right |
| 17 | deepseek: deepseek-flash | `feature.image_input` | yes | yes | `The deepseek-flash model accepts images alongside text` | [page](https://api-docs.deepseek.com/guides/vision/) | 2026-12-24 | right |
| 18 | deepseek: deepseek-flash, deepseek-v4-pro | `feature.no_training` | unknown | not stated for the API |  | see [What we read for the unknowns](#what-we-read-for-the-unknowns) | 2026-12-24 | right |
| 19 | deepseek: deepseek-flash, deepseek-v4-pro | `feature.structured_output` | unknown | yes, in the Responses API | `{"type": "json_schema", "name": ..., "schema": ...} for structured output conforming to the given JSON Schema.` | [page](https://api-docs.deepseek.com/api/create-response.md) | 2026-12-24 | wrongly unknown |
| 20 | deepseek: deepseek-flash, deepseek-v4-pro | `feature.tool_use` | yes | yes | `Tool Calls \| ✓ \| ✓ ... MODEL \| deepseek-flash(1) \| deepseek-v4-pro` | [page](https://api-docs.deepseek.com/quick_start/pricing/) | 2026-12-24 | right |
| 21 | deepseek: deepseek-flash | `limit.prompt_ktok` | 1000 thousand tokens | 1000 thousand tokens | `CONTEXT LENGTH \| 1M` | [page](https://api-docs.deepseek.com/quick_start/pricing/) | 2026-12-24 | right |
| 22 | deepseek: deepseek-flash | `price.input` | $0.3 per million tokens | $0.3 per million tokens at busy hours, half at other times | `1M INPUT TOKENS (CACHE MISS) \| OFF-PEAK \| $0.15 \| $0.66 \| PEAK \| $0.3 \| $1.32 ... MODEL \| deepseek-flash(1) \| deepseek-v4-pro` | [page](https://api-docs.deepseek.com/quick_start/pricing/) | 2026-12-24 | right |
| 23 | deepseek: deepseek-flash | `price.output` | $1.2 per million tokens | $1.2 per million tokens at busy hours, half at other times | `1M OUTPUT TOKENS \| OFF-PEAK \| $0.6 \| $1.98 \| PEAK \| $1.2 \| $3.96 ... MODEL \| deepseek-flash(1) \| deepseek-v4-pro` | [page](https://api-docs.deepseek.com/quick_start/pricing/) | 2026-12-24 | right |
| 24 | deepseek: deepseek-v4-pro | `feature.image_input` | no | no | `Vision \| ✓ \| Not supported ... MODEL \| deepseek-flash(1) \| deepseek-v4-pro` | [page](https://api-docs.deepseek.com/quick_start/pricing/) | 2026-12-24 | right |
| 25 | deepseek: deepseek-v4-pro | `limit.prompt_ktok` | 1000 thousand tokens | 1000 thousand tokens | `CONTEXT LENGTH \| 1M` | [page](https://api-docs.deepseek.com/quick_start/pricing/) | 2026-12-24 | right |
| 26 | deepseek: deepseek-v4-pro | `price.input` | $1.32 per million tokens | $1.32 per million tokens at busy hours, half at other times | `1M INPUT TOKENS (CACHE MISS) \| OFF-PEAK \| $0.15 \| $0.66 \| PEAK \| $0.3 \| $1.32 ... MODEL \| deepseek-flash(1) \| deepseek-v4-pro` | [page](https://api-docs.deepseek.com/quick_start/pricing/) | 2026-12-24 | right |
| 27 | deepseek: deepseek-v4-pro | `price.output` | $3.96 per million tokens | $3.96 per million tokens at busy hours, half at other times | `1M OUTPUT TOKENS \| OFF-PEAK \| $0.6 \| $1.98 \| PEAK \| $1.2 \| $3.96 ... MODEL \| deepseek-flash(1) \| deepseek-v4-pro` | [page](https://api-docs.deepseek.com/quick_start/pricing/) | 2026-12-24 | right |
| 28 | gemini: gemini-3-5-flash-lite | `feature.image_input` | yes | yes | `Inputs Text, Image, Video, Audio, and PDF` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite) | 2026-12-24 | right |
| 29 | gemini: gemini-3-5-flash-lite, gemini-4-hydrogen, gemini-helium | `feature.no_training` | yes | yes | `When you use Paid Services, including, for example, the paid quota of the Gemini API, Google doesn't use your prompts (including associated system instructions, cached content, and files such as images, videos, or documents) or responses to improve our products` | [page](https://ai.google.dev/gemini-api/terms) | 2026-12-24 | right |
| 30 | gemini: gemini-3-5-flash-lite | `feature.structured_output` | yes | yes | `Structured outputs supported` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite) | 2026-12-24 | right |
| 31 | gemini: gemini-3-5-flash-lite | `feature.tool_use` | yes | yes | `Function calling supported` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite) | 2026-12-24 | right |
| 32 | gemini: gemini-3-5-flash-lite | `limit.prompt_ktok` | 1048.576 thousand tokens | 1048.576 thousand tokens | `Input token limit 1,048,576` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite) | 2026-12-24 | right |
| 33 | gemini: gemini-3-5-flash-lite | `price.input` | $0.3 per million tokens | $0.3 per million tokens | `Standard Feature Free Tier Paid Tier, per 1M tokens in USD Input price Free of charge $0.30 (text / image / video / audio)` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite) | 2026-12-24 | right |
| 34 | gemini: gemini-3-5-flash-lite | `price.output` | $2.5 per million tokens | $2.5 per million tokens | `Standard Feature Free Tier Paid Tier, per 1M tokens in USD Input price Free of charge $0.30 (text / image / video / audio) Output price (including thinking tokens) Free of charge $2.50` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite) | 2026-12-24 | right |
| 35 | gemini: gemini-4-hydrogen | `feature.image_input` | yes | yes | `Inputs Text, Image, Video, Audio` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-4-hydrogen) | 2026-12-24 | right |
| 36 | gemini: gemini-4-hydrogen | `feature.structured_output` | yes | yes | `Structured outputs supported` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-4-hydrogen) | 2026-12-24 | right |
| 37 | gemini: gemini-4-hydrogen | `feature.tool_use` | yes | yes | `Function calling supported` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-4-hydrogen) | 2026-12-24 | right |
| 38 | gemini: gemini-4-hydrogen | `limit.prompt_ktok` | 1048.576 thousand tokens | 1048.576 thousand tokens | `Context window (unified input and output token limit) 1,048,576` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-4-hydrogen) | 2026-12-24 | right |
| 39 | gemini: gemini-4-hydrogen | `price.input` | $1.5 per million tokens | $1.5 per million tokens | `Standard Feature Free Tier Paid Tier, per 1M tokens in USD Input price Free of charge $1.50` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-4-hydrogen) | 2026-12-24 | right |
| 40 | gemini: gemini-4-hydrogen | `price.output` | $7.5 per million tokens | $7.5 per million tokens | `Standard Feature Free Tier Paid Tier, per 1M tokens in USD Input price Free of charge $1.50 Output price (including thinking tokens) Free of charge $7.50` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-4-hydrogen) | 2026-12-24 | right |
| 41 | gemini: gemini-helium | `feature.image_input` | yes | yes | `Inputs Text, Image, Video, Audio` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-helium) | 2026-12-24 | right |
| 42 | gemini: gemini-helium | `feature.structured_output` | yes | yes | `Structured outputs supported` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-helium) | 2026-12-24 | right |
| 43 | gemini: gemini-helium | `feature.tool_use` | yes | yes | `Function calling supported` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-helium) | 2026-12-24 | right |
| 44 | gemini: gemini-helium | `limit.prompt_ktok` | 1048.576 thousand tokens | 1048.576 thousand tokens | `Context window (unified input and output token limit) 1,048,576` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-helium) | 2026-12-24 | right |
| 45 | gemini: gemini-helium | `price.input` | $1.5 per million tokens | $1.5 per million tokens | `Standard Feature Free Tier Paid Tier, per 1M tokens in USD Input price Free of charge $1.50` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-helium) | 2026-12-24 | right |
| 46 | gemini: gemini-helium | `price.output` | $7.5 per million tokens | $7.5 per million tokens | `Standard Feature Free Tier Paid Tier, per 1M tokens in USD Input price Free of charge $1.50 Output price (including thinking tokens) Free of charge $7.50` | [page](https://ai.google.dev/gemini-api/docs/models/gemini-helium) | 2026-12-24 | right |
| 47 | mistral: mistral-5-flash, mistral-5-nano, mistral-large-4 | `feature.image_input` | yes | yes | `Image input (vision) Yes` | [page](https://docs.mistral.ai/inference/model-features) | 2026-12-24 | right |
| 48 | mistral: mistral-5-flash | `feature.no_training` | no | no: it may train, and there is no opt-out | `By using Labs or Preview Models, you acknowledge that (i) Mistral AI may use Customer Data and Outputs generated from Labs or Preview Models to train its artificial intelligence models ... Mistral 5 Flash Mistral Ecosystem Open-Weight Public Preview` | [page](https://legal.mistral.ai/terms/commercial-terms-of-service), [page 2](https://docs.mistral.ai/models/mistral-5-flash) | 2026-12-24 | right |
| 49 | mistral: mistral-5-flash, mistral-5-nano, mistral-large-4 | `feature.structured_output` | yes | yes | `Structured Outputs Yes` | [page](https://docs.mistral.ai/inference/model-features) | 2026-12-24 | right |
| 50 | mistral: mistral-5-flash, mistral-5-nano, mistral-large-4 | `feature.tool_use` | yes | yes | `Function Calling Yes` | [page](https://docs.mistral.ai/inference/model-features) | 2026-12-24 | right |
| 51 | mistral: mistral-5-flash | `limit.prompt_ktok` | 1000 thousand tokens | 1000 thousand tokens | `Max input 1M` | [page](https://docs.mistral.ai/inference/model-features) | 2026-12-24 | right |
| 52 | mistral: mistral-5-flash | `price.input` | $0.21 per million tokens | $0.21 per million tokens | `Mistral 5 Flash \| $0.21 \| $0.025 \| $0.6 ... Model \| Input \| Cached input \| Output ... Prices /M Tokens` | [page](https://mistral.ai/pricing/api/) | 2026-12-24 | right |
| 53 | mistral: mistral-5-flash | `price.output` | $0.6 per million tokens | $0.6 per million tokens | `Mistral 5 Flash \| $0.21 \| $0.025 \| $0.6 ... Model \| Input \| Cached input \| Output ... Prices /M Tokens` | [page](https://mistral.ai/pricing/api/) | 2026-12-24 | right |
| 54 | mistral: mistral-5-nano | `feature.no_training` | no | no: it may train, and there is no opt-out | `By using Labs or Preview Models, you acknowledge that (i) Mistral AI may use Customer Data and Outputs generated from Labs or Preview Models to train its artificial intelligence models ... Mistral 5 Nano Mistral Ecosystem Open-Weight Public Preview` | [page](https://legal.mistral.ai/terms/commercial-terms-of-service), [page 2](https://docs.mistral.ai/models/mistral-5-nano) | 2026-12-24 | right |
| 55 | mistral: mistral-5-nano | `limit.prompt_ktok` | 1000 thousand tokens | 1000 thousand tokens | `Max input 1M` | [page](https://docs.mistral.ai/inference/model-features) | 2026-12-24 | right |
| 56 | mistral: mistral-5-nano | `price.input` | $0.105 per million tokens | $0.105 per million tokens | `Mistral 5 Nano \| $0.105 \| $0.0125 \| $0.3 ... Model \| Input \| Cached input \| Output ... Prices /M Tokens` | [page](https://mistral.ai/pricing/api/) | 2026-12-24 | right |
| 57 | mistral: mistral-5-nano | `price.output` | $0.3 per million tokens | $0.3 per million tokens | `Mistral 5 Nano \| $0.105 \| $0.0125 \| $0.3 ... Model \| Input \| Cached input \| Output ... Prices /M Tokens` | [page](https://mistral.ai/pricing/api/) | 2026-12-24 | right |
| 58 | mistral: mistral-large-4 | `feature.no_training` | yes | yes, once training is turned off | `You may opt out of data training for Mistral Studio and related API services by following the steps below ... disable the toggle to prevent API calls and related data from being used to improve Mistral’s services.` | [page](https://help.mistral.ai/en/articles/455207-can-i-opt-out-of-my-input-or-output-data-being-used-for-training) | 2026-12-24 | right |
| 59 | mistral: mistral-large-4 | `limit.prompt_ktok` | 1000 thousand tokens | 1000 thousand tokens | `Context window 1M` | [page](https://docs.mistral.ai/inference/model-features) | 2026-12-24 | right |
| 60 | mistral: mistral-large-4 | `price.input` | $0.7 per million tokens | $0.7 per million tokens | `Input (/M Tokens) $0.7` | [page](https://docs.mistral.ai/models/mistral-large-4-0) | 2026-12-24 | right |
| 61 | mistral: mistral-large-4 | `price.output` | $2.1 per million tokens | $2.1 per million tokens | `Output (/M Tokens) $2.1` | [page](https://docs.mistral.ai/models/mistral-large-4-0) | 2026-12-24 | right |
| 62 | openai: gpt-6-1-terra, gpt-6-1-terra-long | `feature.image_input` | yes | yes | `Input modalities: text, image` | [page](https://developers.openai.com/api/docs/models/gpt-6.1-terra) | 2026-12-24 | right |
| 63 | openai: gpt-6-1-terra, gpt-6-1-terra-long, gpt-6-2-sol, gpt-6-2-sol-long, gpt-6-luna, gpt-6-luna-long | `feature.no_training` | yes | yes | `As of March 1, 2023, data sent to the OpenAI API is not used to train or improve OpenAI models (unless you explicitly opt in to share data with us).` | [page](https://developers.openai.com/api/docs/guides/your-data) | 2026-12-24 | right |
| 64 | openai: gpt-6-1-terra, gpt-6-1-terra-long | `feature.structured_output` | yes | yes | `Supported features streaming structured_outputs` | [page](https://developers.openai.com/api/docs/models/gpt-6.1-terra) | 2026-12-24 | right |
| 65 | openai: gpt-6-1-terra, gpt-6-1-terra-long | `feature.tool_use` | yes | yes, in the Responses API | `Supported features streaming structured_outputs function_calling` | [page](https://developers.openai.com/api/docs/models/gpt-6.1-terra) | 2026-12-24 | right |
| 66 | openai: gpt-6-1-terra | `limit.prompt_ktok` | 272 thousand tokens | 272 thousand tokens | `use Short for requests with up to 272,000 input tokens, including cached input.` | [page](https://developers.openai.com/api/docs/pricing) | 2026-12-24 | right |
| 67 | openai: gpt-6-1-terra | `price.input` | $1 per million tokens | $1 per million tokens | `Standard rates for gpt-6.1-terra (short context). \| Metric \| Price \| Unit \| \| Input \| $1 \| 1M tokens` | [page](https://developers.openai.com/api/docs/models/gpt-6.1-terra) | 2026-12-24 | right |
| 68 | openai: gpt-6-1-terra | `price.output` | $5 per million tokens | $5 per million tokens | `Standard rates for gpt-6.1-terra (short context). \| Metric \| Price \| Unit \| \| Input \| $1 \| 1M tokens \| Cached input \| $0.05 \| 1M tokens \| \| Cache writes \| $1.25 \| 1M tokens \| \| Output \| $5 \| 1M tokens` | [page](https://developers.openai.com/api/docs/models/gpt-6.1-terra) | 2026-12-24 | right |
| 69 | openai: gpt-6-1-terra-long | `limit.prompt_ktok` | 922 thousand tokens | 922 thousand tokens | `Maximum input tokens: 922,000` | [page](https://developers.openai.com/api/docs/models/gpt-6.1-terra) | 2026-12-24 | right |
| 70 | openai: gpt-6-1-terra-long | `price.input` | $2 per million tokens | $2 per million tokens | `gpt-6.1-terra \| $1.00 \| $5.00 \| $0.05 \| $1.25 \| $2.50 \| $2.00 \| $7.50 ... Model \| Short context input \| Short context output \| Short context cached input \| Short context 30m write \| Short context 12h write \| Long context input \| Long context output ... Prices per 1M tokens.` | [page](https://developers.openai.com/api/docs/pricing) | 2026-12-24 | right |
| 71 | openai: gpt-6-1-terra-long | `price.output` | $7.5 per million tokens | $7.5 per million tokens | `gpt-6.1-terra \| $1.00 \| $5.00 \| $0.05 \| $1.25 \| $2.50 \| $2.00 \| $7.50 ... Model \| Short context input \| Short context output \| Short context cached input \| Short context 30m write \| Short context 12h write \| Long context input \| Long context output ... Prices per 1M tokens.` | [page](https://developers.openai.com/api/docs/pricing) | 2026-12-24 | right |
| 72 | openai: gpt-6-2-sol, gpt-6-2-sol-long | `feature.image_input` | yes | yes | `Input modalities: text, image` | [page](https://developers.openai.com/api/docs/models/gpt-6.2-sol) | 2026-12-24 | right |
| 73 | openai: gpt-6-2-sol, gpt-6-2-sol-long | `feature.structured_output` | yes | yes | `Supported features streaming structured_outputs` | [page](https://developers.openai.com/api/docs/models/gpt-6.2-sol) | 2026-12-24 | right |
| 74 | openai: gpt-6-2-sol, gpt-6-2-sol-long | `feature.tool_use` | yes | yes, in the Responses API | `Supported features streaming structured_outputs function_calling` | [page](https://developers.openai.com/api/docs/models/gpt-6.2-sol) | 2026-12-24 | right |
| 75 | openai: gpt-6-2-sol | `limit.prompt_ktok` | 272 thousand tokens | 272 thousand tokens | `use Short for requests with up to 272,000 input tokens, including cached input.` | [page](https://developers.openai.com/api/docs/pricing) | 2026-12-24 | right |
| 76 | openai: gpt-6-2-sol | `price.input` | $2 per million tokens | $2 per million tokens | `Standard rates for gpt-6.2-sol (short context). \| Metric \| Price \| Unit \| \| Input \| $2 \| 1M tokens` | [page](https://developers.openai.com/api/docs/models/gpt-6.2-sol) | 2026-12-24 | right |
| 77 | openai: gpt-6-2-sol | `price.output` | $10 per million tokens | $10 per million tokens | `Standard rates for gpt-6.2-sol (short context). \| Metric \| Price \| Unit \| \| Input \| $2 \| 1M tokens \| Cached input \| $0.1 \| 1M tokens \| \| Cache writes \| $2.5 \| 1M tokens \| \| Output \| $10 \| 1M tokens` | [page](https://developers.openai.com/api/docs/models/gpt-6.2-sol) | 2026-12-24 | right |
| 78 | openai: gpt-6-2-sol-long | `limit.prompt_ktok` | 922 thousand tokens | 922 thousand tokens | `Maximum input tokens: 922,000` | [page](https://developers.openai.com/api/docs/models/gpt-6.2-sol) | 2026-12-24 | right |
| 79 | openai: gpt-6-2-sol-long | `price.input` | $4 per million tokens | $4 per million tokens | `gpt-6.2-sol \| $2.00 \| $10.00 \| $0.10 \| $2.50 \| $5.00 \| $4.00 \| $15.00 ... Model \| Short context input \| Short context output \| Short context cached input \| Short context 30m write \| Short context 12h write \| Long context input \| Long context output ... Prices per 1M tokens.` | [page](https://developers.openai.com/api/docs/pricing) | 2026-12-24 | right |
| 80 | openai: gpt-6-2-sol-long | `price.output` | $15 per million tokens | $15 per million tokens | `gpt-6.2-sol \| $2.00 \| $10.00 \| $0.10 \| $2.50 \| $5.00 \| $4.00 \| $15.00 ... Model \| Short context input \| Short context output \| Short context cached input \| Short context 30m write \| Short context 12h write \| Long context input \| Long context output ... Prices per 1M tokens.` | [page](https://developers.openai.com/api/docs/pricing) | 2026-12-24 | right |
| 81 | openai: gpt-6-luna, gpt-6-luna-long | `feature.image_input` | yes | yes | `Input modalities: text, image` | [page](https://developers.openai.com/api/docs/models/gpt-6-luna) | 2026-12-24 | right |
| 82 | openai: gpt-6-luna, gpt-6-luna-long | `feature.structured_output` | yes | yes | `Supported features streaming structured_outputs` | [page](https://developers.openai.com/api/docs/models/gpt-6-luna) | 2026-12-24 | right |
| 83 | openai: gpt-6-luna, gpt-6-luna-long | `feature.tool_use` | yes | yes | `Supported features streaming structured_outputs function_calling` | [page](https://developers.openai.com/api/docs/models/gpt-6-luna) | 2026-12-24 | right |
| 84 | openai: gpt-6-luna | `limit.prompt_ktok` | 272 thousand tokens | 272 thousand tokens | `use Short for requests with up to 272,000 input tokens, including cached input.` | [page](https://developers.openai.com/api/docs/pricing) | 2026-12-24 | right |
| 85 | openai: gpt-6-luna | `price.input` | $0.1 per million tokens | $0.1 per million tokens | `Standard rates for gpt-6-luna (short context). \| Metric \| Price \| Unit \| \| Input \| $0.1 \| 1M tokens` | [page](https://developers.openai.com/api/docs/models/gpt-6-luna) | 2026-12-24 | right |
| 86 | openai: gpt-6-luna | `price.output` | $0.5 per million tokens | $0.5 per million tokens | `Standard rates for gpt-6-luna (short context). \| Metric \| Price \| Unit \| \| Input \| $0.1 \| 1M tokens \| Cached input \| $0.01 \| 1M tokens \| \| Cache writes \| $0.125 \| 1M tokens \| \| Output \| $0.5 \| 1M tokens` | [page](https://developers.openai.com/api/docs/models/gpt-6-luna) | 2026-12-24 | right |
| 87 | openai: gpt-6-luna-long | `limit.prompt_ktok` | 922 thousand tokens | 922 thousand tokens | `Maximum input tokens: 922,000` | [page](https://developers.openai.com/api/docs/models/gpt-6-luna) | 2026-12-24 | right |
| 88 | openai: gpt-6-luna-long | `price.input` | $0.2 per million tokens | $0.2 per million tokens | `gpt-6-luna \| $0.10 \| $0.50 \| $0.01 \| $0.125 \| $0.25 \| $0.20 \| $0.75 ... Model \| Short context input \| Short context output \| Short context cached input \| Short context 30m write \| Short context 12h write \| Long context input \| Long context output ... Prices per 1M tokens.` | [page](https://developers.openai.com/api/docs/pricing) | 2026-12-24 | right |
| 89 | openai: gpt-6-luna-long | `price.output` | $0.75 per million tokens | $0.75 per million tokens | `gpt-6-luna \| $0.10 \| $0.50 \| $0.01 \| $0.125 \| $0.25 \| $0.20 \| $0.75 ... Model \| Short context input \| Short context output \| Short context cached input \| Short context 30m write \| Short context 12h write \| Long context input \| Long context output ... Prices per 1M tokens.` | [page](https://developers.openai.com/api/docs/pricing) | 2026-12-24 | right |
