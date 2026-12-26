<!-- page: https://developers.openai.com/api/docs/models/gpt-6-luna -->
### Text tokens
Standard rates for `gpt-6-luna` (short context).
| Metric | Price | Unit |
| Input | $0.1 | 1M tokens |
| Cached input | $0.01 | 1M tokens |
| Cache writes | $0.125 | 1M tokens |
| Output | $0.5 | 1M tokens |

## Model details
- Input modalities: text, image
- Maximum input tokens: 922,000

## Supported features
- streaming
- structured_outputs
- function_calling

<!-- page: https://developers.openai.com/api/docs/pricing -->
# Pricing
For models and service tiers with **Long** rates, use **Short** for requests with up to 272,000 input tokens, including cached input. Above 272,000 input tokens, Long rates apply to all input and output tokens in that request.
    Prices per 1M tokens.

### Standard pricing data
| Model | Short context input | Short context output | Short context cached input | Short context 30m write | Short context 12h write | Long context input | Long context output | Long context cached input | Long context 30m write | Long context 12h write |
| gpt-6.2-sol | $2.00 | $10.00 | $0.10 | $2.50 | $5.00 | $4.00 | $15.00 | $0.20 | $5.00 | $10.00 |
| gpt-6.1-terra | $1.00 | $5.00 | $0.05 | $1.25 | $2.50 | $2.00 | $7.50 | $0.10 | $2.50 | $5.00 |
| gpt-6-luna | $0.10 | $0.50 | $0.01 | $0.125 | $0.25 | $0.20 | $0.75 | $0.02 | $0.25 | $0.50 |

# Pricing

### Grouped Pricing Table data

For GPT-6.3 Astra for Law, promotional pricing is available through March 31, 2027. For GPT-6 Astra for Law, GPT-6.2 Astra for Law, GPT-6 Rosalind, and the Healthcare model configurations listed here, promotional pricing is available at least through December 31, 2026. Regional processing (data residency) endpoints are charged a 10% uplift for models released on or after March 5, 2026. For standalone FedRAMP endpoints, GPT-6 Rosalind rates are 10% above the corresponding global rates.

<!-- page: https://developers.openai.com/api/docs/guides/your-data -->
# Data controls in the OpenAI platform
Your data is your data. As of March 1, 2023, data sent to the OpenAI API is not used to train or improve OpenAI models (unless you explicitly opt in to share data with us).

<!-- page: https://developers.openai.com/api/docs/models/gpt-6.1-terra -->
### Text tokens
Standard rates for `gpt-6.1-terra` (short context).
| Metric | Price | Unit |
| Input | $1 | 1M tokens |
| Cached input | $0.05 | 1M tokens |
| Cache writes | $1.25 | 1M tokens |
| Output | $5 | 1M tokens |

## Model details
- Input modalities: text, image
- Maximum input tokens: 922,000

## Supported features
- streaming
- structured_outputs
- function_calling

<!-- page: https://developers.openai.com/api/docs/models/gpt-6.2-sol -->
### Text tokens
Standard rates for `gpt-6.2-sol` (short context).
| Metric | Price | Unit |
| Input | $2 | 1M tokens |
| Cached input | $0.1 | 1M tokens |
| Cache writes | $2.5 | 1M tokens |
| Output | $10 | 1M tokens |

## Model details
- Input modalities: text, image
- Maximum input tokens: 922,000

## Supported features
- streaming
- structured_outputs
- function_calling

<!-- page: https://platform.claude.com/docs/en/about-claude/pricing -->
## Model pricing
| Model | Base input tokens | 5m cache writes | 1h cache writes | Cache hits and refreshes | Output tokens |
| Claude Haiku 5.5 (for prompts up to 100,000 tokens) | $0.10 / MTok | $0.125 / MTok | $0.20 / MTok | $0.01 / MTok | $0.50 / MTok |
| Claude Haiku 5.5 (for prompts over 100,000 tokens) | $0.50 / MTok | $0.625 / MTok | $1 / MTok | $0.05 / MTok | $2.50 / MTok |
* **MTok:** Million tokens. $5 / MTok is $5 for every million tokens.

### Fast mode pricing

| Model | Input | Output |
| ----- | ----- | ----- |
| Claude Opus 5.6 | $8 USD / MTok | $40 USD / MTok |

[Availability of fast mode](https://platform.claude.com/docs/en/build-with-claude/fast-mode#feature-availability) lists the platforms for each model. For Claude Opus 5.6, these prices apply on Claude Models on Google Cloud (Anthropic managed). Fast mode is in research preview for Claude Opus 5.

## Feature-specific pricing

### Data residency pricing

For Claude 4.6 and later models, specifying US-only inference through the `inference_geo` parameter incurs a 1.1x multiplier on all token pricing categories, including input tokens, output tokens, cache writes, and cache reads. On Claude Haiku 5.5, the multiplier also applies to the higher prices for prompts over 100,000 tokens (see [Long context pricing](https://platform.claude.com/docs/en/about-claude/pricing#long-context-pricing)). Global routing (the default) uses standard pricing.

## Model pricing

| Model | Base input tokens | 5m cache writes | 1h cache writes | Cache hits and refreshes | Output tokens |
| :---- | :---- | :---- | :---- | :---- | :---- |
| Claude Sonnet 5.6 | $2 / MTok | $2.50 / MTok | $4 / MTok | $0.10 / MTok<sup>2</sup> | $10 / MTok |

## Model pricing

| Model | Base input tokens | 5m cache writes | 1h cache writes | Cache hits and refreshes | Output tokens |
| :---- | :---- | :---- | :---- | :---- | :---- |
| Claude Opus 5.6 | $4 / MTok | $5 / MTok | $8 / MTok | $0.20 / MTok<sup>2</sup> | $20 / MTok |

<!-- page: https://platform.claude.com/docs/en/about-claude/models/overview -->
## Latest models
If you’re unsure which model to use, start with [Claude Opus 5.6](https://platform.claude.com/docs/en/models/opus-5-6/overview) for most workloads. Use [Claude Fable 5.2](https://platform.claude.com/docs/en/models/fable-5-2/overview) for demanding reasoning and long-horizon agentic work, or when your evals on Claude Opus 5.6 at higher effort still fall short. All current models support text and image input, text output, multilingual capabilities, and tool use. If your organization uses zero data retention, check the [data retention requirements](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention#model-specific-data-retention-requirements) before you choose Claude Opus 5.6 or Claude Fable 5.2.
| Feature | Claude Fable 5.2 | Claude Opus 5.6 | Claude Sonnet 5.6 | Claude Haiku 5.5 |
| :---- | :---- | :---- | :---- | :---- |
| [Pricing](https://platform.claude.com/docs/en/about-claude/pricing) | $8 / input MTok, $40 / output MTok | $4 / input MTok, $20 / output MTok | $2 / input MTok, $10 / output MTok | From $0.10 / input MTok, From $0.50 / output MTok |
| [Context window](https://platform.claude.com/docs/en/build-with-claude/context-windows) | 1M tokens | 1M tokens | 1M tokens | 1M tokens |

<!-- page: https://platform.claude.com/docs/en/build-with-claude/structured-outputs -->
## Availability
Structured outputs are available on every model and eligible for HIPAA readiness.

## How structured outputs work
To pull a name and an email address out of a sales email, you describe those two fields, and Claude’s answer is JSON with those fields. You describe the structure as a JSON schema or as a type in your language, and send it with the request. Claude returns JSON that follows your schema in the response’s text content block.

<!-- page: https://privacy.claude.com/en/articles/7996868-is-my-data-used-for-model-training -->
# Is my data used for model training?
By default, we will not use your inputs or outputs from our commercial products *(e.g. Claude for Work, Anthropic API, Claude Gov, etc.)* to train our models.

<!-- page: https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite -->
## Pricing {#pricing}
Standard
Feature
Free Tier
Paid Tier, per 1M tokens in USD
Input price
Free of charge
$0.30 (text / image / video / audio)
Output price (including thinking tokens)
Free of charge
$2.50

## gemini-3.5-flash-lite {#gemini-35-flash-lite}
**Inputs**
Text, Image, Video, Audio, and PDF
**Input token limit**
1,048,576
[**Function calling**](/docs/function-calling)
supported
[**Structured outputs**](/docs/structured-output)
supported

# Gemini 3.5 Flash-Lite

## Pricing {#pricing}

Context caching price

</td>
<td>

Not available

</td>
<td>

$0.03    
$1.00 / 1,000,000 tokens per hour (storage price)

# Gemini 3.5 Flash-Lite

## Pricing {#pricing}

* A customer-submitted request to Gemini may result in one or
more queries to Google Search. You will be charged for each individual search
query performed.

** Can be tested in Google AI Studio.


Priority

<table>
<thead>
<tr>
<th>

Feature

</th>
<th>

Free Tier

</th>
<th>

Paid Tier, per 1M tokens in USD

</th>
</tr>
</thead>
<tbody>
<tr>
<th>

Input price

</th>
<th>

Free of charge

</th>
<th>

$0.54 (text / image / video / audio)

<!-- page: https://ai.google.dev/gemini-api/terms -->
### How Google Uses Your Data {#data-use-paid}
When you use Paid Services, including, for example, the paid quota of the Gemini
API, Google doesn't use your prompts (including associated system instructions,
cached content, and files such as images, videos, or documents) or responses to
improve our products, and will process your prompts and responses in accordance

## Use Restrictions {#use-restrictions}

You may only access the Services (or make API Clients available to users) within
an [available region](/docs/available-regions). **You may use
only Paid Services when making API Clients available to users in the European
Economic Area, Switzerland, or the United Kingdom.**

### How Google Uses Your Data {#data-use-unpaid}

If you're in the European Economic Area, Switzerland, or the United Kingdom, the
terms under "[How Google uses Your Data](/docs/terms#data-use-paid)" in
"[Paid Services](/docs/terms#paid-services)" apply to all Services, including Google AI
Studio and unpaid quota in the Gemini API, even though they are offered free of
charge.

<!-- page: https://ai.google.dev/gemini-api/docs/models/gemini-4-hydrogen -->
## Pricing {#pricing}
Standard
Feature
Free Tier
Paid Tier, per 1M tokens in USD
Input price
Free of charge
$1.50
Output price (including thinking tokens)
Free of charge
$7.50

## gemini-4-hydrogen {#gemini-4-hydrogen}
**Inputs**
Text, Image, Video, Audio, and [Documents](/docs/document-processing) (PDF, Office, OpenDocument)
**Context window (unified input and output token limit)**
1,048,576
[**Function calling**](/docs/function-calling)
supported
[**Structured outputs**](/docs/structured-output)
supported

# Gemini Hydrogen

## Pricing {#pricing}

Context caching price

</td>
<td>

Free of charge

</td>
<td>

$0.075   
Implicit caching only (explicit caching is not supported).

# Gemini Hydrogen

## Pricing {#pricing}

[No](/docs/terms)

</td>
</tr>
</tbody>
</table>

Priority

<table>
<thead>
<tr>
<th>

Feature

</th>
<th>

Free Tier

</th>
<th>

Paid Tier, per 1M tokens in USD

</th>
</tr>
</thead>
<tbody>
<tr>
<th>

Input price

</th>
<th>

Free of charge

</th>
<th>

$2.70

<!-- page: https://ai.google.dev/gemini-api/docs/models/gemini-helium -->
## Pricing {#pricing}
Standard
Feature
Free Tier
Paid Tier, per 1M tokens in USD
Input price
Free of charge
$1.50
Output price (including thinking tokens)
Free of charge
$7.50

## gemini-helium {#gemini-helium}
**Inputs**
Text, Image, Video, Audio, and [Documents](/docs/document-processing) (PDF, Office, OpenDocument)
**Context window (unified input and output token limit)**
1,048,576
[**Function calling**](/docs/function-calling)
supported
[**Structured outputs**](/docs/structured-output)
supported

# Gemini Helium

## Pricing {#pricing}

Context caching price

</td>
<td>

Free of charge

</td>
<td>

$0.075   
Implicit caching only (explicit caching is not supported).

# Gemini Helium

## Pricing {#pricing}

[No](/docs/terms)

</td>
</tr>
</tbody>
</table>

Priority

<table>
<thead>
<tr>
<th>

Feature

</th>
<th>

Free Tier

</th>
<th>

Paid Tier, per 1M tokens in USD

</th>
</tr>
</thead>
<tbody>
<tr>
<th>

Input price

</th>
<th>

Free of charge

</th>
<th>

$2.70

<!-- page: https://mistral.ai/pricing/api/ -->
## Generalist models
Prices /M Tokens
| Model | Input | Cached input | Output |
| [Mistral 5 Nano](https://docs.mistral.ai/models/mistral-5-nano) | $0.105 | $0.0125 | $0.3 |
| [Mistral 5 Flash](https://docs.mistral.ai/models/mistral-5-flash) | $0.21 | $0.025 | $0.6 |
| [GLM 5.3 Flash](https://docs.mistral.ai/models/zai-glm-5-3-flash) | $0.15 | $0.03 | $0.5 |
| [Ministral 3 (3B)](https://docs.mistral.ai/models/ministral-3-3b-25-12) | $0.1 | - | $0.1 |

# Pricing

## Generalist models

Regional inference (+10%)

# Pricing

## Generalist models

| Model | Input | Cached input | Output |
| --- | --- | --- | --- |
| [Mistral Large 4](https://docs.mistral.ai/models/mistral-large-4-0) | $0.7 | $0.07 | $2.1 |

<!-- page: https://docs.mistral.ai/inference/model-features -->
## Specifications
| Specifications | [Voxtral Mini Transcribe Realtime 3.1](https://docs.mistral.ai/models/voxtral-mini-transcribe-realtime-3-1) | [Voxtral Mini TTS 3.1](https://docs.mistral.ai/models/voxtral-mini-tts-3-1) | [Voxtral Small Transcribe 3.1](https://docs.mistral.ai/models/voxtral-small-transcribe-3-1) | [Voxtral Mini Transcribe 3.1](https://docs.mistral.ai/models/voxtral-mini-transcribe-3-1) | [Mistral 5 Nano](https://docs.mistral.ai/models/mistral-5-nano) | [Mistral 5 Flash](https://docs.mistral.ai/models/mistral-5-flash) | [GLM-5.4](https://docs.mistral.ai/models/zai-glm-5-4)Third-party | [Clipstral](https://docs.mistral.ai/models/mistral-multimodal-embed) | [DeepSeek V4.1 Flash 1017](https://docs.mistral.ai/models/deepseek-v4-flash-1017)Third-party | [GLM 5.3 Flash](https://docs.mistral.ai/models/zai-glm-5-3-flash)Third-party | [Voxtral Mini Transcribe 3](https://docs.mistral.ai/models/voxtral-mini-transcribe-3-0) | [Voxtral Mini TTS 3](https://docs.mistral.ai/models/voxtral-mini-tts-3-0) | [Voxtral Mini Transcribe Realtime 3](https://docs.mistral.ai/models/voxtral-mini-transcribe-realtime-3-0) | [Voxtral Small Transcribe 3](https://docs.mistral.ai/models/voxtral-small-transcribe-3-0) | [Mistral Large 4](https://docs.mistral.ai/models/mistral-large-4-0) | [GLM 5.3](https://docs.mistral.ai/models/zai-glm-5-3)Third-party | [Shieldstral](https://docs.mistral.ai/models/shieldstral-1-0) | [OCR 4.1](https://docs.mistral.ai/models/ocr-4-1) | [Mistral Small 4](https://docs.mistral.ai/models/mistral-small-4-0-26-03) | [Mistral Moderation 2](https://docs.mistral.ai/models/mistral-moderation-26-03) | [OCR 3](https://docs.mistral.ai/models/ocr-3-25-12) | [Ministral 3 (14B)](https://docs.mistral.ai/models/ministral-3-14b-25-12) | [Ministral 3 (8B)](https://docs.mistral.ai/models/ministral-3-8b-25-12) | [Ministral 3 (3B)](https://docs.mistral.ai/models/ministral-3-3b-25-12) | [Voxtral Small](https://docs.mistral.ai/models/voxtral-small-25-07) | [Codestral Embed](https://docs.mistral.ai/models/codestral-embed-25-05) | [Mathstral 7B](https://docs.mistral.ai/models/mathstral-7b-0-1) | [Mistral Next](https://docs.mistral.ai/models/mistral-next) | [Mistral Embed](https://docs.mistral.ai/models/mistral-embed-23-12) | [Crashstral](https://docs.mistral.ai/models/mistral-crash-dynamics-0-1) | [Timestral 1.0 5M](https://docs.mistral.ai/models/timestral-1-0-5m) | [Timestral 1.0 28M](https://docs.mistral.ai/models/timestral-1-0-28m) | [Timestral 1.0 123M](https://docs.mistral.ai/models/timestral-1-0-123m) | [Timestral 1.0 209M](https://docs.mistral.ai/models/timestral-1-0-209m) | [Timestral](https://docs.mistral.ai/models/timestral) | [Ministral 3](https://docs.mistral.ai/models/ministral-3) | [Mistral 7B](https://docs.mistral.ai/models/mistral-7b) | [Magistral Small](https://docs.mistral.ai/models/magistral-small) | [Magistral Medium](https://docs.mistral.ai/models/magistral-medium) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Context window | 64K | Not listed | 64K | 64K | 1M | 1M | 1M | Not listed | 1M | 1M | 32K | Not listed | Not listed | 32K | 1M | 1M | 32K | Not listed | 256K | 128K | Not listed | 256K | 256K | 256K | 32K | 8K | 32K | Not listed | 8K | Not listed | 32K | 32K | 32K | 32K | Not listed | Not listed | Not listed | Not listed | Not listed |
| Max input | Not listed | Not listed | Not listed | Not listed | 1M | 1M | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed | Not listed |

## Feature support
| Features | [Voxtral Mini Transcribe Realtime 3.1](https://docs.mistral.ai/models/voxtral-mini-transcribe-realtime-3-1) | [Voxtral Mini TTS 3.1](https://docs.mistral.ai/models/voxtral-mini-tts-3-1) | [Voxtral Small Transcribe 3.1](https://docs.mistral.ai/models/voxtral-small-transcribe-3-1) | [Voxtral Mini Transcribe 3.1](https://docs.mistral.ai/models/voxtral-mini-transcribe-3-1) | [Mistral 5 Nano](https://docs.mistral.ai/models/mistral-5-nano) | [Mistral 5 Flash](https://docs.mistral.ai/models/mistral-5-flash) | [GLM-5.4](https://docs.mistral.ai/models/zai-glm-5-4)Third-party | [Clipstral](https://docs.mistral.ai/models/mistral-multimodal-embed) | [DeepSeek V4.1 Flash 1017](https://docs.mistral.ai/models/deepseek-v4-flash-1017)Third-party | [GLM 5.3 Flash](https://docs.mistral.ai/models/zai-glm-5-3-flash)Third-party | [Voxtral Mini Transcribe 3](https://docs.mistral.ai/models/voxtral-mini-transcribe-3-0) | [Voxtral Mini TTS 3](https://docs.mistral.ai/models/voxtral-mini-tts-3-0) | [Voxtral Mini Transcribe Realtime 3](https://docs.mistral.ai/models/voxtral-mini-transcribe-realtime-3-0) | [Voxtral Small Transcribe 3](https://docs.mistral.ai/models/voxtral-small-transcribe-3-0) | [Mistral Large 4](https://docs.mistral.ai/models/mistral-large-4-0) | [GLM 5.3](https://docs.mistral.ai/models/zai-glm-5-3)Third-party | [Shieldstral](https://docs.mistral.ai/models/shieldstral-1-0) | [OCR 4.1](https://docs.mistral.ai/models/ocr-4-1) | [Mistral Small 4](https://docs.mistral.ai/models/mistral-small-4-0-26-03) | [Mistral Moderation 2](https://docs.mistral.ai/models/mistral-moderation-26-03) | [OCR 3](https://docs.mistral.ai/models/ocr-3-25-12) | [Ministral 3 (14B)](https://docs.mistral.ai/models/ministral-3-14b-25-12) | [Ministral 3 (8B)](https://docs.mistral.ai/models/ministral-3-8b-25-12) | [Ministral 3 (3B)](https://docs.mistral.ai/models/ministral-3-3b-25-12) | [Voxtral Small](https://docs.mistral.ai/models/voxtral-small-25-07) | [Codestral Embed](https://docs.mistral.ai/models/codestral-embed-25-05) | [Mathstral 7B](https://docs.mistral.ai/models/mathstral-7b-0-1) | [Mistral Next](https://docs.mistral.ai/models/mistral-next) | [Mistral Embed](https://docs.mistral.ai/models/mistral-embed-23-12) | [Crashstral](https://docs.mistral.ai/models/mistral-crash-dynamics-0-1) | [Timestral 1.0 5M](https://docs.mistral.ai/models/timestral-1-0-5m) | [Timestral 1.0 28M](https://docs.mistral.ai/models/timestral-1-0-28m) | [Timestral 1.0 123M](https://docs.mistral.ai/models/timestral-1-0-123m) | [Timestral 1.0 209M](https://docs.mistral.ai/models/timestral-1-0-209m) | [Timestral](https://docs.mistral.ai/models/timestral) | [Ministral 3](https://docs.mistral.ai/models/ministral-3) | [Mistral 7B](https://docs.mistral.ai/models/mistral-7b) | [Magistral Small](https://docs.mistral.ai/models/magistral-small) | [Magistral Medium](https://docs.mistral.ai/models/magistral-medium) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Function Calling | No | No | No | No | Yes | Yes | Yes | No | Yes | Yes | No | No | No | No | Yes | Yes | No | No | Yes | No | No | Yes | Yes | Yes | Yes | No | No | No | No | No | No | No | No | No | No | No | No | No | No |
| Structured Outputs | No | No | No | No | Yes | Yes | Yes | No | Yes | Yes | No | No | No | No | Yes | Yes | No | No | Yes | No | No | Yes | Yes | Yes | Yes | No | No | No | No | No | No | No | No | No | No | No | No | No | No |
| Image input (vision) | No | No | No | No | Yes | Yes | No | Yes | Yes | Yes | No | No | No | No | Yes | No | Yes | Yes | Yes | No | Yes | Yes | Yes | Yes | No | No | No | No | No | No | No | No | No | No | No | No | No | No | No |

<!-- page: https://legal.mistral.ai/terms/commercial-terms-of-service -->
## 4. Mistral AI Use of Customer Data and Outputs
**4.3. Labs or Preview Models.** Mistral AI may provide its commercial Customers access to experimental, preview or pre-release models identified as such, including those identifiable by the prefix “labs” in AI Studio (“**Labs or Preview Models**”) for testing purposes. Labs or PreviewModels are exclusively available to Mistral AI’s commercial Customers and are restricted to professional use only. By using Labs or Preview Models, you acknowledge that (i) Mistral AI may use Customer Data and Outputs generated from Labs or Preview Models to train its artificial intelligence models and (ii) the opt-out preferences you selected for other Mistral AI Products (including through zero data retention) does not apply to Labs or Preview Models. If you do not want your data or outputs used for training, do not use Labs or Preview Models.

<!-- page: https://docs.mistral.ai/models/mistral-5-nano -->
# Mistral 5 Nano
Mistral Ecosystem Open-Weight
Public Preview

<!-- page: https://docs.mistral.ai/models/mistral-5-flash -->
# Mistral 5 Flash
Mistral Ecosystem Open-Weight
Public Preview

<!-- page: https://docs.mistral.ai/models/mistral-large-4-0 -->
# Mistral Large 4
Input (/M Tokens)
$0.7
Output (/M Tokens)
$2.1

<!-- page: https://help.mistral.ai/en/articles/455207-can-i-opt-out-of-my-input-or-output-data-being-used-for-training -->
# Can I opt out of my input or output data being used for training?

In certain cases, your input and output data (such as conversations, documents, and other user-provided content) **may be included in Mistral’s model training programs**.

# Opt out of Mistral Studio and API data training (via the Admin panel)
You may opt out of data training for **Mistral Studio** and related **API services** by following the steps below:
1. In the [Admin panel](https://admin.mistral.ai/), open the **Privacy** menu in the left-hand navigation bar.
2. Under the `Anonymous improvement data` section, **disable** the toggle to prevent API calls and related data from being used to improve Mistral’s services.

🔑 **Vibe and API opt-out toggles are separate.** Opting out of one does not opt you out of the other — you must configure each toggle individually.

<!-- page: https://api-docs.deepseek.com/quick_start/pricing/ -->
## Model Details[​](https://api-docs.deepseek.com/quick_start/pricing/#model-details)
| MODEL | | | deepseek-flash(1) | deepseek-v4-pro |
| CONTEXT LENGTH | | | 1M | |
| [Tool Calls](https://api-docs.deepseek.com/guides/tool_calls/) | | ✓ | ✓ | |
| [Vision](https://api-docs.deepseek.com/guides/vision/) | | ✓ | Not supported | |
| 1M INPUT TOKENS (CACHE MISS) | OFF-PEAK | $0.15 | $0.66 | |
| PEAK | $0.3 | $1.32 | | |
| 1M OUTPUT TOKENS | OFF-PEAK | $0.6 | $1.98 | |
| PEAK | $1.2 | $3.96 | | |

# Models & Pricing

## Model Details[​](https://api-docs.deepseek.com/quick_start/pricing/#model-details)

(2) Off-peak rates are half of the peak rates. Peak hours are 01:00 - 04:00 and 06:00 - 10:00 UTC, Monday through Friday, excluding Chinese public holidays. All other hours are off-peak, including weekends and Chinese public holidays in full.

# Models & Pricing

## Model Details[​](https://api-docs.deepseek.com/quick_start/pricing/#model-details)

| | | | | |
| --- | --- | --- | --- | --- |
| PRICING(2) | 1M INPUT TOKENS (CACHE HIT) | OFF-PEAK | $0.003 | $0.022 |
| PEAK | $0.006 | $0.044 | | |

<!-- page: https://api-docs.deepseek.com/guides/vision/ -->
# Vision
The `deepseek-flash` model accepts images alongside text, so you can ask the model to describe pictures, read text from screenshots, analyze charts, and more. The legacy model name `deepseek-v4-flash-vision-exp` is still accepted, but the model has been retired and its requests are served by the latest Flash model as well.

<!-- page: https://docs.mistral.ai/models/zai-glm-5-3-flash -->
# GLM 5.3 Flash

Z.AI's GLM 5.3 Flash is a multimodal 320B-parameter (18B active) Mixture-of-Experts model. Built for developer agent workflows, visual coding, and complex tool-use tasks. The model is served without Mistral modifications.

<!-- page: https://docs.mistral.ai/inference/model-lifecycle -->
### Public Preview

- Have no guaranteed path to General Availability, and may be retired before reaching it.

## Deprecation policy

| Stage | Notice period |
| Public Preview | 1 month |
| Third-party models | 1 month |

<!-- page: https://api-docs.deepseek.com/api/create-response.md -->
### schema-create-response-request

    ID of the model to use. Use `deepseek-flash` or `deepseek-v4-pro`.

        The output format. `{"type": "text"}` (default) for plain text; `{"type": "json_object"}` for JSON mode; `{"type": "json_schema", "name": ..., "schema": ...}` for structured output conforming to the given JSON Schema.

<!-- page: https://developers.openai.com/api/docs/guides/latest-model/gpt-6.2-astra.md -->
### Update API and model parameters

- **Tool calling:** Use the [**Responses API**](https://developers.openai.com/api/docs/guides/migrate-to-responses#migrating-from-chat-completions). GPT-6.2 Astra and GPT-6.2 Sol support Chat Completions, but tool calling requires Responses.

<!-- page: https://ai.google.dev/gemini-api/docs/caching -->
## Upcoming Gemini 4 caching and pricing changes {#gemini-4-caching-pricing-changes}

### What changes on January 12, 2027 {#caching-changes-jan-2027}

* Paid cache writes: Tokens written to the cache are billed at 1.25x your service tier's base input rate. You can turn off cache writes on any request.

# Context caching

> Starting January 12, 2027, cache writes on all Gemini 4 models cost 1.25x your service tier's base input rate. In exchange, prompt caching becomes more predictable with a default minimum 5-minute TTL for the 95% read discount (0.05x). You can opt out of cache writes ahead of time. See [Upcoming Gemini 4 caching and pricing changes](/docs/caching#gemini-4-caching-pricing-changes).

<!-- page: https://platform.claude.com/docs/en/build-with-claude/fast-mode -->
Fast mode is available for Claude Fable 5.2, Claude Mythos 5.2, and Claude Opus 5.5. For Claude Opus 5.6, it’s available on Claude Models on Google Cloud (Anthropic managed) and Claude Models on Google Cloud (Google managed). It’s in research preview for Claude Opus 5. [Availability](https://platform.claude.com/docs/en/build-with-claude/fast-mode#feature-availability) lists the platforms for each model.

#### Claude API

| API | Status | Models |
| ----- | ----- | ----- |
| [Messages API](https://platform.claude.com/docs/en/build-with-claude/working-with-messages) | Available | [Claude Fable 5.2](https://platform.claude.com/docs/en/models/fable-5-2/overview), [Claude Mythos 5.2](https://platform.claude.com/docs/en/models/mythos-5-2/overview), [Claude Opus 5.5](https://platform.claude.com/docs/en/models/opus-5-5/overview) |
