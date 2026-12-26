# The blind test, project by project

[accuracy.md](../accuracy.md) has the short version. This is the detail: how the projects were chosen, what was wrong, what the vendor says, and whether it is fixed.

## How the projects were chosen

On 25 December 2026, before any run, we wrote down one project for each kind of tool. Each came from one GitHub topic search: 300 to 3,000 stars, most stars first, changed since 1 December 2026, not archived, under 100 MB. We took the first project that passed all of these:

- It is an app or a starter that someone puts online. Not a library, a tutorial, a list, or the product of a vendor we compare.
- Its normal setup needs that kind of tool.
- Its name was nowhere in our docs, tests, code or notes.
- It was not already used for another kind.

For logins nothing passed, so there we allowed up to 8,000 stars. No project was swapped after its result was known.

| Kind | Search topics | Project |
|---|---|---|
| Database | postgresql, self-hosted | [openship](https://github.com/openshiporg/openship/tree/04a4621ea0e04e7ceef72fa56ce795672831f64e) |
| App hosting | socket-io | [Vynchronize](https://github.com/kyle8998/Vynchronize/tree/5ba335ac26ea3fa33ad533b73d0050c35bf20c16) |
| Server | sqlite, self-hosted | [databasement](https://github.com/David-Crty/databasement/tree/5b93c9cf67a622b4f0b59c8ca5bcc84f6d83abba) |
| Logins | clerk | [petdex](https://github.com/crafter-station/petdex/tree/917ede68d558e80330a3bb09261c73e349941d47) |
| Payments | stripe, nextjs | [velobase-harness](https://github.com/velobase/velobase-harness/tree/a8dd7f5bf031bac16e17d4ebdd434d77142d2d94) |
| Email | resend | [open-scouts](https://github.com/firecrawl/open-scouts/tree/992224cd92ace72e68fd00f0512e5a87f2a6acce) |
| AI model | openai, nextjs | [nextcrm-app](https://github.com/pdovhomilja/nextcrm-app/tree/f51d3b9170c1f76919886d1a2ddf1c3f34ac3ec1) |

## How it was checked

- **Two checkers, both AI agents.** Each read all 1,419 facts, the code, the picks, the bills and the sentences, and did not see the other's work. A third AI agent read the vendor's page for each difference and decided. In doubt, it counted against us.
- **They rarely found the same mistake.** One found 15 wrong facts, the other 19, and only 2 were the same. So there are probably wrong facts that both missed.
- **Needs** are counted only for the kind of tool we looked for. One checker also saw needs we missed for other kinds, such as a separate worker in velobase-harness. Those are not in the numbers.

## What the first run got wrong

"Our quote" means that the value is true, but the words we showed do not prove it. That counts as wrong.

### openship, a database

11 facts wrong, 2 wrongly unknown. The pick was not sound.

| Tool | What was wrong | Facts | The vendor's words | Settled | Fixed |
|---|---|---|---|---|---|
| PlanetScale | Our quote named extra transfer, but not that it is charged | 9 | "[Usage beyond the included defaults is charged based on the costs for that resource](https://planetscale.com/docs/postgres/pricing)" | Wrong. One checker of two saw it | Yes, #72 |
| Render Free | We said writes stop when the storage is full. Render suspends the database | 1 | "[Render automatically suspends the database](https://render.com/docs/postgresql-creating-connecting)" | Wrong. Both saw it | Yes, #72 |
| Aiven Developer | We gave 15 connections as settled. Another Aiven page says 20 | 1 | "[`max_connections` limit set to `20`](https://aiven.io/docs/platform/concepts/service-pricing)" | Wrong. One of two | Yes, but it took three tries: #72, #75, #77 |
| Aiven, four plans | LISTEN/NOTIFY and session locks were unknown | 2 | "[This mode supports all PostgreSQL features](https://aiven.io/docs/products/postgresql/troubleshooting/troubleshooting-connection-pooling)", about session pooling | Wrongly unknown. One of two | Yes, #72. We worked it out, and say so since #77 |

- **Pick:** Neon Launch at $7.86. Aiven Developer costs $5 and probably fits. We left it out because of the unknown about locks, and the report did not say so. The two checkers disagreed. We counted it as not sound, because "the cheapest that fits" was not shown. After #72 the pick is Aiven Developer.
- **Sentences:** 4 not proven, all because of the same doubt.

### Vynchronize, app hosting

3 facts wrong. The pick, Fly.io Free at $0, was sound.

| Tool | What was wrong | Facts | The vendor's words | Settled | Fixed |
|---|---|---|---|---|---|
| Heroku Basic | Our quote said "10 process types", not that it runs workers | 1 | The [price page](https://www.heroku.com/pricing/) names background workers only from Standard | Wrong. One of two | Yes, #72 |
| Heroku Performance-M and Standard-2X | Our quote said "Includes all Standard features" or "all Basic features", not what those are | 2 | The [price page](https://www.heroku.com/pricing/) lists them beside the smaller plans | Wrong. One of two | Yes, #72 |

### databasement, a server

3 facts wrong. The pick was not sound.

| Tool | What was wrong | Facts | The vendor's words | Settled | Fixed |
|---|---|---|---|---|---|
| Hetzner | Our quote named Helsinki, not that these plans are sold there | 1 | "[eu-central HEL1](https://www.hetzner.com/cloud/regular-performance)", beside the plans | Wrong. One of two | Yes, #72 |
| Vultr, US and Europe | Our quotes named New Jersey and Frankfurt, not the plans | 2 | The [plans list](https://api.vultr.com/v2/plans) gives the places for each plan | Wrong. One of two | Yes, #72 |

- **Pick:** Vultr with 0.5 GB of memory at $3.50. The project's own Helm file asks for [512 MB for the app](https://github.com/David-Crty/databasement/blob/5b93c9cf67a622b4f0b59c8ca5bcc84f6d83abba/helm/databasement/values.yaml#L59) and [256 MB for its worker](https://github.com/David-Crty/databasement/blob/5b93c9cf67a622b4f0b59c8ca5bcc84f6d83abba/helm/databasement/values.yaml#L85). Both checkers called it too small. Since #69 we read such files, and two 1 GB servers tie at $5: Linode Nanode and Vultr.
- **Sentences:** 2 false, both "the lowest-cost plan that fits". 1 not proven: the tip said New Jersey, but its link shows only the code `ewr`.

### petdex, logins

12 facts wrong, 1 wrongly unknown. The pick, Clerk Hobby at $0, was sound.

| Tool | What was wrong | Facts | The vendor's words | Settled | Fixed |
|---|---|---|---|---|---|
| Auth0, ten Essentials sizes and Free | We said more teams than the limit are stopped | 11 | "[we will not break your app or block your customers](https://auth0.com/blog/how-to-monitor-auth0-usage-metrics/)" | Wrong. One of two | Yes, #70 |
| Auth0 Free | We said more company connections than one are stopped | 1 | "[Auth0 generally does not prevent your application from exceeding its feature limits](https://auth0.com/blog/how-to-monitor-auth0-usage-metrics/)" | Wrong. One of two | Yes, #70 |
| Auth0 Free | What happens past its users was unknown | 1 | "[your tenant is automatically upgraded to the next tier](https://auth0.com/blog/why-did-my-auth0-bill-change/)", after three months in a row over a limit | Wrongly unknown. One of two | Yes, #70 |

- **Need missed:** sign-in with GitHub and other accounts. The code [reads them from Clerk](https://github.com/crafter-station/petdex/blob/917ede68d558e80330a3bb09261c73e349941d47/src/app/api/submit/route.ts#L62). Both saw it. Fixed in #71.

### velobase-harness, payments

2 facts wrong, 1 wrongly unknown. The pick, Stripe with Billing at $51, was sound.

| Tool | What was wrong | Facts | The vendor's words | Settled | Fixed |
|---|---|---|---|---|---|
| PayPal Expanded | We said it has no subscriptions. It has them at another price | 1 | "[Subscription payments are already built into PayPal Checkout and Expanded Checkout.](https://www.paypal.com/us/business/accept-payments/recurring-payments)" | Wrong. Both saw it | Yes, #70. The plan is now named "one-time" |
| Stripe Tax | Our note gave only 0.5%. Through the payment APIs it is 50 cents a payment | 1 | "[Taxes on transactions created through Stripe's payment APIs or any payment processor](https://stripe.com/tax/pricing)" | Wrong. One of two | Yes, #70 |
| PayPal | Charging for what was used was unknown | 1 | "[Pay on a fixed date based on usage or consumption](https://developer.paypal.com/v5/checkout/recurring-payments)" | Wrongly unknown. One of two | Yes for PayPal Checkout, #70. For Expanded it is unknown again since #75, because PayPal states no fee for it |

- **Needs:** charging for use was missed. The code saves a card "[for metered/usage-based billing](https://github.com/velobase/velobase-harness/blob/a8dd7f5bf031bac16e17d4ebdd434d77142d2d94/src/server/order/routers/procedures/create-setup-intent.ts#L7)". One need had a false reason: we said we saw no service that pays sales tax, but [two are built in](https://github.com/velobase/velobase-harness/blob/a8dd7f5bf031bac16e17d4ebdd434d77142d2d94/docs/en/integrations/payment/README.md#L12). Both fixed in #71. Charging for use is now an open question with its reason.
- **Sentences:** 1 false. "The only must-have need in this project" was true only for payments. Fixed in #68.

### open-scouts, email

1 fact wrong. The pick, Amazon SES at $0.30, was sound.

| Tool | What was wrong | Facts | The vendor's words | Settled | Fixed |
|---|---|---|---|---|---|
| Amazon SES | Our note said keeping the mailing list is up to you | 1 | "[With Amazon SES list management, you manage your own mailing lists, known as contact lists](https://docs.aws.amazon.com/ses/latest/dg/sending-email-list-management.html)" | Wrong. One of two | Yes, #70 |

### nextcrm-app, an AI model

No fact wrong. The pick, Ministral 3 (3B) at $1.20, was sound.

- **Needs missed:** [tools](https://github.com/pdovhomilja/nextcrm-app/blob/f51d3b9170c1f76919886d1a2ddf1c3f34ac3ec1/lib/enrichment/agent-architecture/core/agent-base.ts#L84) and [answers in a fixed JSON shape](https://github.com/pdovhomilja/nextcrm-app/blob/f51d3b9170c1f76919886d1a2ddf1c3f34ac3ec1/lib/enrichment/services/openai.ts#L250). Both saw it. We had read only part of the files. The picked model has both. Fixed in #71 and #73.
- **Sentences:** 1 false. "Its current plan there is not known", but the code names its models. Fixed in #68.

## What the checks after the fixes found

Not blind: these are the same seven projects. Two new checkers, again AI agents, read each round apart.

### After round 1

| What was wrong | Facts | Fixed |
|---|---|---|
| Aiven Developer: we said to plan for 15 connections. Aiven [keeps up to six](https://aiven.io/docs/products/postgresql/reference/pg-connection-limits) of them | 1 | In #75, fully in #77 |
| DigitalOcean databases, US and Europe: "[Not every plan size is available in every region](https://docs.digitalocean.com/products/databases/postgresql/details/availability/)" | 2 | #75, #77 |
| PayPal Expanded, charging for use: we said no | 1 | #75: unknown, with the reason |
| Linode, extra transfer: our quote gave a price per hour and named no GB | 3 | #75 |

- **Needs at the wrong level:** charging for use in velobase-harness, and fixed JSON answers in nextcrm-app. The JSON need is a must since #73. The other stays a question, and both checkers of the next round agreed.
- **False sentences:** two in openship about 15 connections, one in openship that called our own guess about backups the project's wish, and one in Vynchronize about "its own Dockerfile", which it does not have. **Not proven:** one in petdex, a $0 for company sign-in that did not say it counts one person. Fixed in #74, #75 and #77.

### After round 2

| What was wrong | Facts | Fixed |
|---|---|---|
| Aiven, three plans: "can count on 9 connections". Aiven calls the rest "[an upper limit, not a guarantee](https://aiven.io/docs/products/postgresql/reference/pg-connection-limits)" | 3 | #77 |
| Supabase Pro, second sign-in step: true, but our quote stopped at the Free plan | 1 | #77 |
| DigitalOcean, 2 and 4 GB in the US: wrongly unknown. Its own examples create both in New York | 1 | #77 |

- **False sentence:** the same Aiven promise in openship's summary. **Not proven:** "keeps 6" where Aiven says up to 6, and "switch on subscriptions in your Stripe account", a step that no page shows. Fixed in #76 and #77.

### After round 3, the last check

Both checkers agree on every result: 1,494 facts, 1,493 right, 0 wrong. They read the 41 changed facts in full, and 10 others each. Nothing below is fixed.

| What was wrong | Facts | The vendor's words |
|---|---|---|
| WorkOS, passkeys on the $0 plan: wrongly unknown. WorkOS includes them, and only advises its $99 domain first | 1 | "[Developers should configure an AuthKit custom domain before enabling passkeys in production](https://workos.com/docs/authkit/passkeys)" |

- **False sentence, by the AI,** in nextcrm-app: "Nobody has yet answered whether Mistral keeps what you send private." The open question was about the project: must the company promise not to train on your data? Mistral [says what it does](https://help.mistral.ai/en/articles/455207-can-i-opt-out-of-my-input-or-output-data-being-used-for-training), and the same report says it too.
- **True, but something is left out:** databasement's report does not say that a 1 GB server leaves about 0.25 GB for the system. petdex's does not say beside the pick for passkeys that [Supabase calls them experimental](https://supabase.com/docs/guides/auth/passkeys). open-scouts' tip leaves out the switch to the cheaper Amazon SES plan, which the summary has.
