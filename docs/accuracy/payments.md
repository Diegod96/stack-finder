# Payments: what we show against what vendors say

Every payment fact in the saved reports for `ridafkih/keeper.sh` and `cobudget/cobudget`, checked against the vendor's own live page.

This is the check from **before** the fixes. For the check after them, see [accuracy.md](../accuracy.md).

## 1. Totals

| Facts | Right | Wrong | Wrongly unknown | Could not check |
|---|---|---|---|---|
| 49 | 48 | 0 | 1 | 0 |

Checked on 2026-12-24.

- Wrong facts marked verified: 0
- Facts we show as unknown: 2 (one is right)
- Sound picks: 1 of 2

All 47 quotes are on their pages, and each belongs to the right plan, unit and period. The prices are for a business in the US, paid by a US card.

## 2. Problems

| ID | Tool and plans | Fact | Our value | Vendor's value | Quote | Link | Date | Result | Cause |
|---|---|---|---|---|---|---|---|---|---|
| 16 | PayPal: cards | feature.subscriptions | unknown | no: subscriptions cost 3.49% + $0.49, which is the other plan | "Subscription payments are already built into PayPal Checkout and Expanded Checkout." and "3.49%" "+ $0.49 per USD transaction" | [paypal.com/us/business/accept-payments/recurring-payments](https://www.paypal.com/us/business/accept-payments/recurring-payments) | 2026-12-24 | wrongly unknown | `prices/lists/payments.toml`: PayPal's recurring payments page is not in our source list. It gives one price for subscriptions and names no lower one for cards. The other plan (row 20) is right. No pick changes. |

### Right, but the note leaves something out

These do not change the totals. People read the notes to compare tools, so the gaps matter.

- **Row 16, the note.** The report says only "The pages do not say". Our list has a better note, "PayPal sells subscriptions, but does not say that one paid by card gets this rate". The live run read the pages again, found nothing, and replaced it (`ai/facts.py`).
- **Fees on sales tax.** Only the Creem and Polar notes say the fee is also taken on the sales tax. It is for Stripe and Paddle too, so the notes make those two look cheaper than they are. Stripe's own example charges "[2.90% × 110.00 + 0.30 USD](https://support.stripe.com/questions/managed-payments-pricing)" on a $100 sale with $10 tax. Paddle takes [5% of the price the buyer pays](https://www.paddle.com/legal/terms), and only then takes off the tax (clauses 3.1 and 3.2).
- **Foreign cards.** Creem says "[No international card fees](https://www.creem.io/pricing)". We do not show that, though Stripe, Polar and PayPal each add 1.5% and their notes say so.
- **Row 13, Paddle under $10.** Our note says Paddle "asks you to contact it". Its page says "[you can contact us for bespoke pricing](https://www.paddle.com/pricing)". It is a choice, and 5% + 50¢ still applies if you do not.
- **Row 40, doing the tax with Stripe.** The note gives the price of Managed Payments but not of [Stripe Tax](https://stripe.com/tax/pricing). Tax Basic is 0.5% of each payment and only works out and collects the tax. Tax Complete also files it, from $90 a month.

### Left out of the reports

- **PayPal Expanded Checkout.** Cards cost [2.89% + $0.29](https://www.paypal.com/us/business/pricing), with no monthly fee. For one-time payments that is less than Stripe: $43.40 against $44.00 at side project size. So a project with no subscriptions would get a different cheapest plan. It does not change these two picks, because PayPal's price for subscriptions is 3.49% + $0.49.
- **Polar's Early Member rate.** Accounts made before May 27, 2026 keep [4% + 40¢, plus 0.5% for subscriptions](https://polar.sh/resources/pricing). New accounts cannot get it, so leaving it out of the list is right. But keeper.sh used Polar before that date (its [Polar database column](https://github.com/ridafkih/keeper.sh/blob/ffeb3b825e0e6a97d4664a984bc6e840d5cc593e/packages/database/drizzle/0012_vengeful_thena.sql#L4) dates from December 2025), so it may pay this rate today. The code cannot show it.
- **PayPal Micropayments.** [4.99% + $0.09](https://www.paypal.com/us/business/paypal-business-fees), for small payments, if PayPal accepts your application. Its page does not say if subscriptions qualify.

## 3. Project needs

| Project | Need | We said | The code says | File and line (link at the commit we read) | Result |
|---|---|---|---|---|---|
| keeper.sh | Subscriptions | must | Yes. Pro costs $9 a month or $79 a year, and the app waits for Polar's subscription messages | [plans.ts:25](https://github.com/ridafkih/keeper.sh/blob/ffeb3b825e0e6a97d4664a984bc6e840d5cc593e/applications/web/src/config/plans.ts#L25), [polar-subscription-sync.ts:25](https://github.com/ridafkih/keeper.sh/blob/ffeb3b825e0e6a97d4664a984bc6e840d5cc593e/services/api/src/utils/polar-subscription-sync.ts#L25) | right |
| keeper.sh | Charges for what was used | unknown | No. Two fixed prices, and Pro has no limits to charge for. Asking is harmless | [plans.ts:15](https://github.com/ridafkih/keeper.sh/blob/ffeb3b825e0e6a97d4664a984bc6e840d5cc593e/applications/web/src/config/plans.ts#L15), [constants.ts:2](https://github.com/ridafkih/keeper.sh/blob/ffeb3b825e0e6a97d4664a984bc6e840d5cc593e/packages/premium/src/constants.ts#L2) | right |
| keeper.sh | Pays sales tax for you | unknown, with a question | It has this today, through Polar. The code cannot show if the owner insists on it. The question is the right one, but the pick ignores it (part 4) | [checkout.ts:46](https://github.com/ridafkih/keeper.sh/blob/ffeb3b825e0e6a97d4664a984bc6e840d5cc593e/applications/web/src/utils/checkout.ts#L46), [auth package.json:18](https://github.com/ridafkih/keeper.sh/blob/ffeb3b825e0e6a97d4664a984bc6e840d5cc593e/packages/auth/package.json#L18) | right |
| keeper.sh | Pays out to other sellers | unknown | None in the payment code. It sells only its own plan | [plans.ts:15](https://github.com/ridafkih/keeper.sh/blob/ffeb3b825e0e6a97d4664a984bc6e840d5cc593e/applications/web/src/config/plans.ts#L15) | right |
| keeper.sh | Monthly budget | unknown | Code cannot show it | | right |
| cobudget | Subscriptions | must | Yes. A group pays €20 a month or €200 a year | [create-checkout-session.ts:98](https://github.com/cobudget/cobudget/blob/fc667f08ca21df02d332fc719d5aac40441c99bc/ui/pages/api/stripe/create-checkout-session.ts#L98), [UpgradeGroupModal.tsx:44](https://github.com/cobudget/cobudget/blob/fc667f08ca21df02d332fc719d5aac40441c99bc/ui/components/Elements/UpgradeGroupModal.tsx#L44) | right |
| cobudget | Charges for what was used | unknown | No. Two fixed prices | [plans.ts:1](https://github.com/cobudget/cobudget/blob/fc667f08ca21df02d332fc719d5aac40441c99bc/ui/server/stripe/plans.ts#L1) | right |
| cobudget | Pays sales tax for you | unknown: "The code cannot show who takes care of sales tax" | For contributions it does show it. The app adds each project's own VAT rate on the receiver's Stripe account, so the receiver is the seller. For cobudget's own subscription it only collects the buyer's tax number | [create-checkout-session.ts:50](https://github.com/cobudget/cobudget/blob/fc667f08ca21df02d332fc719d5aac40441c99bc/ui/pages/api/stripe/create-checkout-session.ts#L50), [line 100](https://github.com/cobudget/cobudget/blob/fc667f08ca21df02d332fc719d5aac40441c99bc/ui/pages/api/stripe/create-checkout-session.ts#L100) | right to ask, but the reason is not true |
| cobudget | Pays out to other sellers | must | Yes. Each round connects its own Stripe account, and cobudget keeps only the tip | [connect-round.ts:41](https://github.com/cobudget/cobudget/blob/fc667f08ca21df02d332fc719d5aac40441c99bc/ui/pages/api/stripe/connect-round.ts#L41), [create-checkout-session.ts:259](https://github.com/cobudget/cobudget/blob/fc667f08ca21df02d332fc719d5aac40441c99bc/ui/pages/api/stripe/create-checkout-session.ts#L259) | right |
| cobudget | Monthly budget | unknown | Code cannot show it | | right |

We missed no payment need in either project. We did miss the real price in both: $9 for keeper.sh and €20 for cobudget. We assume $20.

## 4. Picks

### The sums

Demo is 5 payments of $20, side project 50 of $20, launch 1,000 of $30. All match the reports.

| Plan | Demo | Side project | Launch |
|---|---|---|---|
| Stripe Payments with Billing, the pick for both | 5 × $0.30 + 3.6% of $100 = $5.10 | 50 × $0.30 + 3.6% of $1,000 = $51.00 | 1,000 × $0.30 + 3.6% of $30,000 = $1,380.00 |
| Creem, second for keeper.sh | 5 × $0.40 + 3.9% of $100 = $5.90 | 50 × $0.40 + 3.9% of $1,000 = $59.00 | 1,000 × $0.40 + 3.9% of $30,000 = $1,570.00 |
| PayPal Checkout, second for cobudget | 5 × $0.49 + 3.49% of $100 = $5.94 | 50 × $0.49 + 3.49% of $1,000 = $59.40 | 1,000 × $0.49 + 3.49% of $30,000 = $1,537.00 |

At launch the second for keeper.sh is Polar Growth: $100 + 1,000 × $0.35 + 3.6% of $30,000 = $1,530.00.

**Stripe's 0.7% is right, and it does add to 2.9% + $0.30.** Stripe lists "[Additional fees (for example, Stripe Billing fees for subscription payments)](https://support.stripe.com/questions/managed-payments-pricing)" as charged on top. It is for subscription payments only. We count it on every payment, and the note says so. That is exact for keeper.sh and too high for cobudget.

### keeper.sh: Stripe Payments with Billing. Sound: no

The plan fits the one must, and the $51.00 is right for what it counts. But it is not a like-for-like swap. Polar is the seller today and files the sales tax. With Stripe, that work moves to the owner. We say so in the summary, yet the pick is made as if it cost nothing.

| To replace what Polar does, at side project size | A month |
|---|---|
| Creem | $59.00 |
| Polar Starter or Paddle | $75.00 |
| Stripe with Managed Payments (3.5% more) | $86.00 |
| Stripe with Tax Complete (from $90) | $141.00 |
| Stripe with Tax Basic (0.5% more). You still file the tax yourself | $56.00 |

So Stripe is $8 cheaper than Creem only if the owner files the tax for free. If "Pays sales tax for you" becomes a must, the pick becomes Creem. Until someone answers, a fair report would show both answers side by side.

At keeper.sh's real price of $9, 50 payments cost $31.20 on Stripe and $37.55 on Creem. The order stays the same.

- **The flip sentence** says "No amount we are unsure of changes it within its likely range." True: Stripe stays cheapest for 10 to 300 payments and for $5 to $50. But "What would change it" has a real answer, the sales tax question, and the sentence hides it.
- **The summary** is true.
- **The explanation** is true. "The project's code waits to hear when a paid subscription changes" is hard to follow. "The project sells subscriptions" would do.
- **The setup tip** is true and the most useful sentence in the report. The link is right: its table shows who the seller is. It does not give the cost of any way to handle the tax.

### cobudget: Stripe Payments with Billing. Sound: yes

It is the only cheap plan that offers both musts, and the project already uses it. Creem, Paddle and Polar do not allow marketplaces. Only PayPal Checkout also fits, for $8.40 more.

- **The bill is too high for this project.** Contributions are charged on the receiver's own Stripe account (`type: "standard"`), so [Stripe takes its fee from them](https://docs.stripe.com/connect/direct-charges-fee-payer-behavior), and there are no Connect fees. Cobudget pays only for its own subscriptions. This does not change the pick.
- **The bill is in dollars at US prices.** Cobudget sells in euros. The report does not say that a European business has other prices.
- **The flip sentence** is the same as above, and true.
- **The summary and explanation** are true.
- **The setup tip** is true, and the link is right. But "Before you go live" does not fit a project that already runs on Stripe, and it pays rounds, not "sellers".

### Which costs in the notes could change the pick

Worked out for side project size. "Share" is the part of the sales paid with foreign cards.

| Cost we leave out | keeper.sh | cobudget |
|---|---|---|
| Foreign cards, +1.5% on Stripe and none on Creem | Creem becomes cheaper above a 53% share, or 32% if Stripe also changes the currency (+1%) | No change. PayPal adds the same 1.5% |
| Paying out the money | Helps Stripe. Creem takes $7 or 1%, whichever is higher: about $9.41 for one payout a month. Stripe [charges nothing](https://docs.stripe.com/payouts) for normal payouts. Creem then wins only above a 70% share with a currency change, and never without one | No change |
| Sales tax work | Changes it. See the table above | No change. PayPal does not do it either |
| Connect, $2 a seller and 0.25% + $0.25 a payout | Not used | Does not apply here. If it did, three sellers a month would add $9.25, more than the $8.40 gap, before any similar PayPal cost |

### Stories

- **Missing stories are a failed load, and the page says the wrong thing.** keeper.sh shows none for Stripe or Polar and prints "None found for Stripe, Polar." The cobudget run, 24 seconds later, found three for each. An empty answer is kept for 24 hours, so if the first search had worked, the second run would have shown none too. When a search fails, `stories/hn.py` only writes a log line, and the page cannot tell "failed" from "none". That breaks our rule that a failed page never becomes "no".
- **Two of three Stripe stories are not about the payment service.** One is about a job interview at Stripe. One is Stripe Atlas, which sets up companies.
- **Two links are dead and two no longer show the story.** Both the violin story and the eBay story give a "not found" page. The Polar and Astro post is gone from polar.sh, and the Seafile link now opens Seafile's product page.
- **Some are too old to help.** Two PayPal stories are from 2012. The Mitchell Hashimoto post is about Polar in 2024, when it helped fund open source.
- The three Paddle stories, the Creem interview and the Polar license article are about the right tool.

### Causes, and what we would change

1. **The pick treats losing a feature the project has today as free** (`rules/`, keeper.sh). When a tool in use gives the project something and the pick does not, show the best plan that keeps it, with its price, and name the question as what would change the answer.
2. **A failed story search looks like "none found"** (`stories/hn.py`, `web/src/components/stories.tsx`). Pass the failure to the page and say "could not load".
3. **One PayPal page is missing** (`prices/lists/payments.toml`, row 16). Add the recurring payments page, and set subscriptions on the card plan to "no" with the 3.49% price as proof.
4. **A live re-read replaces a written note with a generic one** (`ai/facts.py`, row 16). Keep our note when the pages do not say.
5. **Notes do not cover the same costs for each tool** (`prices/lists/payments.toml`, rows 7, 13, 40, 43, 44, 48 and 49, and Paddle's 12). Say for every tool if the fee is taken on sales tax, and what foreign cards and payouts cost.
6. **PayPal Expanded Checkout is not in the list** (`prices/lists/payments.toml`). It is the cheapest plan for one-time payments.
7. **Stories match on the company name** (`categories/payments.py`). Ask for a payment word next to "Stripe" and "PayPal", as we do for Paddle, and drop links that no longer load.

## 5. All facts

| ID | Tool and plans | Fact | Our value | Vendor's value | Quote | Link | Date | Result |
|---|---|---|---|---|---|---|---|---|
| 1 | Creem: pay-as-you-go | feature.marketplace_payouts | false | not allowed | "Products that operate marketplaces or facilitate third-party merchant-funded customer payouts" | [docs.creem.io/merchant-of-record/account-reviews/account-reviews.md](https://docs.creem.io/merchant-of-record/account-reviews/account-reviews.md) | 2026-12-24 | right |
| 2 | Creem: pay-as-you-go | feature.merchant_of_record | true | yes, digital products only | "When customers make a purchase through CREEM, they are technically buying from us as the Merchant of Record. This means we handle all aspects of the transaction, including payment processing, sales tax collection" | [docs.creem.io/merchant-of-record/what-is.md](https://docs.creem.io/merchant-of-record/what-is.md) | 2026-12-24 | right |
| 3 | Creem: pay-as-you-go | feature.subscriptions | true | yes | "Subscription management" | [creem.io/pricing](https://www.creem.io/pricing) | 2026-12-24 | right |
| 4 | Creem: pay-as-you-go | feature.usage_billing | true | yes | "Usage-based billing" | [creem.io/pricing](https://www.creem.io/pricing) | 2026-12-24 | right |
| 5 | Creem: pay-as-you-go | percent.payment (Payments) | 3.9% | 3.9% | "3.9%+40¢ per successful transaction" | [creem.io/pricing](https://www.creem.io/pricing) | 2026-12-24 | right |
| 6 | Creem: pay-as-you-go | price.base (Monthly fee) | $0.00 a month | $0 | "Monthly fees $0" | [creem.io/pricing](https://www.creem.io/pricing) | 2026-12-24 | right |
| 7 | Creem: pay-as-you-go | price.payment (Payments) | $0.40 a payment | $0.40 | "The fixed fee is $0.40 USD." | [creem.io/pricing](https://www.creem.io/pricing) | 2026-12-24 | right |
| 8 | Paddle: pay-as-you-go | feature.marketplace_payouts | false | not allowed | "Any product or service that enables non-Paddle Sellers to sell products and services to customers, such as digital marketplaces" | [paddle.com/help/start/intro-to-paddle/what-am-i-not-allowed-to-sell-on-paddle](https://www.paddle.com/help/start/intro-to-paddle/what-am-i-not-allowed-to-sell-on-paddle) | 2026-12-24 | right |
| 9 | Paddle: pay-as-you-go | feature.merchant_of_record | true | yes, software only | "Start selling globally with Paddle as your Merchant of Record." and "We collect the correct rate of tax, track the filing deadlines, prepare our records, submit sales tax returns" | [paddle.com/pricing](https://www.paddle.com/pricing) | 2026-12-24 | right |
| 10 | Paddle: pay-as-you-go | feature.subscriptions | true | yes | "Manage subscriptions and grow revenue from recurring billing, with everything you need in one place." | [paddle.com/pricing](https://www.paddle.com/pricing) | 2026-12-24 | right |
| 11 | Paddle: pay-as-you-go | feature.usage_billing | true | yes, your code counts the use | "Paddle bills the customer at the next renewal, with the plan and the metered usage as separate line items." | [developer.paddle.com/get-started/how-paddle-works/ai-companies.md](https://developer.paddle.com/get-started/how-paddle-works/ai-companies.md) | 2026-12-24 | right |
| 12 | Paddle: pay-as-you-go | percent.checkout (Checkout payments) | 5% | 5% | "5% + 50¢ per Checkout transaction" | [paddle.com/pricing](https://www.paddle.com/pricing) | 2026-12-24 | right |
| 13 | Paddle: pay-as-you-go | price.checkout (Checkout payments) | $0.50 a payment | $0.50 | "5% + 50¢ per Checkout transaction" | [paddle.com/pricing](https://www.paddle.com/pricing) | 2026-12-24 | right |
| 14 | PayPal: cards checkout | feature.marketplace_payouts | true | yes, after approval | "Use PayPal Complete Payments to process multiparty payments for your marketplace or platform" | [developer.paypal.com/platforms/overview.md](https://developer.paypal.com/platforms/overview.md) | 2026-12-24 | right |
| 15 | PayPal: cards checkout | feature.merchant_of_record | false | no, you are the seller | "it is solely your responsibility to assess, collect, report, and remit the correct taxes to the appropriate authority." | [paypal.com/us/legalhub/paypal/useragreement-full](https://www.paypal.com/us/legalhub/paypal/useragreement-full) | 2026-12-24 | right |
| 16 | PayPal: cards | feature.subscriptions | unknown | no: subscriptions cost 3.49% + $0.49, which is the other plan | "Subscription payments are already built into PayPal Checkout and Expanded Checkout." and "3.49%" "+ $0.49 per USD transaction" | [paypal.com/us/business/accept-payments/recurring-payments](https://www.paypal.com/us/business/accept-payments/recurring-payments) | 2026-12-24 | wrongly unknown |
| 17 | PayPal: cards checkout | feature.usage_billing | unknown | not stated. Read: subscriptions overview, pricing plans and v6 guide, recurring payments page, business pricing, fee page, usage-based billing API | Base URL(s): "https://api-m.sandbox.paypal.com" | [developer.paypal.com/api/usage-based-billing/v1](https://developer.paypal.com/api/usage-based-billing/v1) | 2026-12-24 | right |
| 18 | PayPal: cards | percent.payment (Card payments) | 2.99% | 2.99% | "\| Standard Credit and Debit Card Payments \| 2.99% + fixed fee \|" | [paypal.com/us/business/paypal-business-fees](https://www.paypal.com/us/business/paypal-business-fees) | 2026-12-24 | right |
| 19 | PayPal: cards | price.payment (Card payments) | $0.49 a payment | $0.49 | "\| US dollar \| 0.49 USD \|" | [paypal.com/us/business/paypal-business-fees](https://www.paypal.com/us/business/paypal-business-fees) | 2026-12-24 | right |
| 20 | PayPal: checkout | feature.subscriptions | true | yes | "Subscriptions let you bill customers at regular intervals rather than collect one-time payments." | [developer.paypal.com/subscriptions/about.md](https://developer.paypal.com/subscriptions/about.md) | 2026-12-24 | right |
| 21 | PayPal: checkout | percent.payment (PayPal payments) | 3.49% | 3.49% | "\| PayPal Checkout \| 3.49% + fixed fee \|" | [paypal.com/us/business/paypal-business-fees](https://www.paypal.com/us/business/paypal-business-fees) | 2026-12-24 | right |
| 22 | PayPal: checkout | price.payment (PayPal payments) | $0.49 a payment | $0.49 | "\| US dollar \| 0.49 USD \|" | [paypal.com/us/business/paypal-business-fees](https://www.paypal.com/us/business/paypal-business-fees) | 2026-12-24 | right |
| 23 | Polar: growth pro scale starter | feature.marketplace_payouts | false | not allowed | "It also lists what isn't supported, such as physical goods, human services, marketplaces and high-risk or regulated categories" | [polar.sh/docs/merchant-of-record/acceptable-use/introduction.md](https://polar.sh/docs/merchant-of-record/acceptable-use/introduction.md) | 2026-12-24 | right |
| 24 | Polar: growth pro scale starter | feature.merchant_of_record | true | yes, digital products only | "As your MoR, Polar resells your software, so it's Polar's job, not yours, to collect sales tax and VAT and pay it to tax authorities around the world." | [polar.sh/docs/merchant-of-record/introduction.md](https://polar.sh/docs/merchant-of-record/introduction.md) | 2026-12-24 | right |
| 25 | Polar: growth pro scale starter | feature.subscriptions | true | yes | "Each renewal creates a new order and charges the customer's saved payment method, until you or the customer end it." | [polar.sh/docs/features/subscriptions/introduction.md](https://polar.sh/docs/features/subscriptions/introduction.md) | 2026-12-24 | right |
| 26 | Polar: growth pro scale starter | feature.usage_billing | true | yes | "charges a customer for the usage a meter records, billed after the period ends." | [polar.sh/docs/features/usage-based-billing/billing.md](https://polar.sh/docs/features/usage-based-billing/billing.md) | 2026-12-24 | right |
| 27 | Polar: growth | percent.payment (Payments) | 3.6% | 3.6% | "\| Growth \| $100 /mo \| 3.6% + 35¢ \| Prioritized Support \|" | [polar.sh/resources/pricing](https://polar.sh/resources/pricing) | 2026-12-24 | right |
| 28 | Polar: growth | price.base (Growth plan) | $100.00 a month | $100.00 a month | "\| Growth \| $100 /mo \| 3.6% + 35¢ \| Prioritized Support \|" | [polar.sh/resources/pricing](https://polar.sh/resources/pricing) | 2026-12-24 | right |
| 29 | Polar: growth | price.payment (Payments) | $0.35 a payment | $0.35 a payment | "\| Growth \| $100 /mo \| 3.6% + 35¢ \| Prioritized Support \|" | [polar.sh/resources/pricing](https://polar.sh/resources/pricing) | 2026-12-24 | right |
| 30 | Polar: pro | percent.payment (Payments) | 3.8% | 3.8% | "\| Pro \| $20 /mo \| 3.8% + 40¢ \| Prioritized Support \|" | [polar.sh/resources/pricing](https://polar.sh/resources/pricing) | 2026-12-24 | right |
| 31 | Polar: pro | price.base (Pro plan) | $20.00 a month | $20.00 a month | "\| Pro \| $20 /mo \| 3.8% + 40¢ \| Prioritized Support \|" | [polar.sh/resources/pricing](https://polar.sh/resources/pricing) | 2026-12-24 | right |
| 32 | Polar: pro | price.payment (Payments) | $0.40 a payment | $0.40 a payment | "\| Pro \| $20 /mo \| 3.8% + 40¢ \| Prioritized Support \|" | [polar.sh/resources/pricing](https://polar.sh/resources/pricing) | 2026-12-24 | right |
| 33 | Polar: scale | percent.payment (Payments) | 3.4% | 3.4% | "\| Scale \| $400 /mo \| 3.4% + 30¢ \| Slack + Prioritized Support \|" | [polar.sh/resources/pricing](https://polar.sh/resources/pricing) | 2026-12-24 | right |
| 34 | Polar: scale | price.base (Scale plan) | $400.00 a month | $400.00 a month | "\| Scale \| $400 /mo \| 3.4% + 30¢ \| Slack + Prioritized Support \|" | [polar.sh/resources/pricing](https://polar.sh/resources/pricing) | 2026-12-24 | right |
| 35 | Polar: scale | price.payment (Payments) | $0.30 a payment | $0.30 a payment | "\| Scale \| $400 /mo \| 3.4% + 30¢ \| Slack + Prioritized Support \|" | [polar.sh/resources/pricing](https://polar.sh/resources/pricing) | 2026-12-24 | right |
| 36 | Polar: starter | percent.payment (Payments) | 5% | 5% | "\| Starter \| Free \| 5% + 50¢ \| Standard Support \|" | [polar.sh/resources/pricing](https://polar.sh/resources/pricing) | 2026-12-24 | right |
| 37 | Polar: starter | price.base (Starter plan) | $0.00 a month | $0.00 a month | "\| Starter \| Free \| 5% + 50¢ \| Standard Support \|" | [polar.sh/resources/pricing](https://polar.sh/resources/pricing) | 2026-12-24 | right |
| 38 | Polar: starter | price.payment (Payments) | $0.50 a payment | $0.50 a payment | "\| Starter \| Free \| 5% + 50¢ \| Standard Support \|" | [polar.sh/resources/pricing](https://polar.sh/resources/pricing) | 2026-12-24 | right |
| 39 | Stripe: payments payments-billing | feature.marketplace_payouts | true | yes, with Connect | "This charge type helps marketplaces split payments between multiple parties." | [docs.stripe.com/connect/separate-charges-and-transfers](https://docs.stripe.com/connect/separate-charges-and-transfers) | 2026-12-24 | right |
| 40 | Stripe: payments payments-billing | feature.merchant_of_record | false | no, you are the seller | "\| Merchant of record \| Stripe \| Your business \|" | [docs.stripe.com/payments/managed-payments](https://docs.stripe.com/payments/managed-payments) | 2026-12-24 | right |
| 41 | Stripe: payments | feature.subscriptions | false | no, needs Billing | "\| Support for subscriptions \| Available with Billing \| Available with Billing \|" | [docs.stripe.com/payments/managed-payments](https://docs.stripe.com/payments/managed-payments) | 2026-12-24 | right |
| 42 | Stripe: payments | feature.usage_billing | false | no, needs Billing | "With Stripe Billing, you can set up and integrate different types of usage-based pricing models with your SaaS product." | [docs.stripe.com/billing/subscriptions/usage-based](https://docs.stripe.com/billing/subscriptions/usage-based) | 2026-12-24 | right |
| 43 | Stripe: payments | percent.card (Card payments) | 2.9% | 2.9% | "2.9% + $0.30per successful transaction for domestic cards" | [stripe.com/pricing](https://stripe.com/pricing) | 2026-12-24 | right |
| 44 | Stripe: payments | price.card (Card payments) | $0.30 a payment | $0.30 | "2.9% + $0.30per successful transaction for domestic cards" | [stripe.com/pricing](https://stripe.com/pricing) | 2026-12-24 | right |
| 45 | Stripe: payments-billing | feature.subscriptions | true | yes | "Power subscriptions, launch usage-based pricing1, and send invoices." | [stripe.com/pricing](https://stripe.com/pricing) | 2026-12-24 | right |
| 46 | Stripe: payments-billing | feature.usage_billing | true | yes | "With Stripe Billing, you can set up and integrate different types of usage-based pricing models with your SaaS product." | [docs.stripe.com/billing/subscriptions/usage-based](https://docs.stripe.com/billing/subscriptions/usage-based) | 2026-12-24 | right |
| 47 | Stripe: payments-billing | percent.billing (Billing, for subscriptions) | 0.7% | 0.7% of subscription volume | "Subscriptions 0.7%of subscription volume" | [stripe.com/pricing](https://stripe.com/pricing) | 2026-12-24 | right |
| 48 | Stripe: payments-billing | percent.card (Card payments) | 2.9% | 2.9% | "2.9% + $0.30per successful transaction for domestic cards" | [stripe.com/pricing](https://stripe.com/pricing) | 2026-12-24 | right |
| 49 | Stripe: payments-billing | price.card (Card payments) | $0.30 a payment | $0.30 | "2.9% + $0.30per successful transaction for domestic cards" | [stripe.com/pricing](https://stripe.com/pricing) | 2026-12-24 | right |
