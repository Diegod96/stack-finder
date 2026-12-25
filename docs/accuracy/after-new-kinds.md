# After the fixes: logins, payments, email and AI models

This is the last check, on eight live reports made on 25 December 2026 after one round of fixes. The two login reports were made last, after one more fix to how list changes reach the site. [accuracy.md](../accuracy.md) has the short version. The checks from before the fixes list every fact: [logins](logins.md), [payments](payments.md), [email](email.md) and [AI models](ai-models.md).

## Facts

| Area | Facts before | Right before | Facts after | Right after | Wrong after | Wrongly unknown after |
|---|---|---|---|---|---|---|
| Logins | 167 | 155 | 349 | 349 | 0 | 0 |
| Payments | 49 | 48 | 82 | 82 | 0 | 0 |
| Email | 95 | 91 | 130 | 130 | 0 | 0 |
| AI models | 89 | 88 | 101 | 101 | 0 | 0 |
| All | 400 | 382 | 662 | 662 | 0 | 0 |

- **Checked in full:** the facts that were new or changed. That is 212 for logins, 48 for payments, 56 for email and 22 for AI models. For each we read the value, plan, unit, period, quote and note on the vendor's own page.
- **The rest** kept their earlier result. We checked each quote against its page again.
- **Quotes:** every page we cite loaded on 2026-12-25. Some quotes join a table's heading with its cells, so they are not on the page word for word. We read those tables and every value is right.
- **More facts does not mean more kinds of fact.** Logins grew most, mainly because we list each size of Auth0's plans as its own plan. The same kind of fact is then counted once for each size.
- **No second reviewer** went over this count, so we may have missed some.

### What was wrong before, and is right now

| Tool | What was wrong | Facts | Now |
|---|---|---|---|
| Auth0, eight paid plans | We said logins stop past the limit. Auth0 moves you to the next size | 8 | Says you pay for the next size |
| Supabase Auth | We asked for "SAML or OIDC" but had read only the SAML row | 4 | The need now says SAML, which is what Supabase means. The notes say how other systems connect |
| Mailgun Foundation | We showed the price of a bigger plan as a second price band | 3 | One extra price, $1.30 per 1,000 emails. The bigger plan is listed by itself |
| Mailgun Free | We said it stops past 3,000 emails a month, with a quote about its daily limit | 1 | Unknown |
| PayPal, card payments | Subscriptions were unknown | 1 | No. PayPal charges its higher checkout price for them |
| DeepSeek | Answers in a fixed JSON shape were unknown | 1 | Yes, in its Responses API |

### Rightly unknown

We looked for a vendor page that states each of these and found none.

| Tool | Fact | What the pages do say |
|---|---|---|
| Auth0 Free | What happens past 25,000 users | Nothing. Its staff give different answers on its forum |
| Google Identity Platform | Teams with roles | You can [keep each customer's users apart](https://cloud.google.com/identity-platform/docs/multi-tenancy-managing-tenants) and build roles yourself |
| Google Identity Platform | Passkeys | Its lists of ways to sign in leave them out |
| Supabase Auth | Teams with roles | You can [build roles yourself](https://supabase.com/docs/guides/api/custom-claims-and-role-based-access-control-rbac) |
| PayPal, all plans | Charging for what was used | It [describes an API](https://developer.paypal.com/api/usage-based-billing/v1) for it, but only on its test address, and does not say who can use it |
| Mailgun Free | What happens past 3,000 emails a month | Only what happens past the [daily limit](https://help.mailgun.com/hc/en-us/articles/43583501539355-Mailgun-Integration-Guide-Replit-AI-Powered-Email-Setup) |
| DeepSeek | Training on what you send through its API | Its [privacy policy](https://cdn.deepseek.com/policies/en-US/deepseek-privacy-policy.html) says input can be used for training unless you opt out, but not if that covers the API |

### Notes that could say more

The values are right, but the note leaves something out. None changes a pick.

- **Stripe Tax Complete:** the $90 a month needs a one-year contract.
- **Amazon SES:** the note says attachments cost $0.12 per GB. Amazon's own examples charge it on the whole message.
- **Polar:** a payout in another currency costs 0.25% to 1% more.
- **Creem:** a payout in crypto costs 2%.

## Picks

We worked out the bills by hand at three sizes. The runner-up is the best plan from another vendor.

| Size | Users | Teams | Payments | Emails | AI tokens in / out |
|---|---|---|---|---|---|
| Demo | 50 | 5 | 5 of $20 | 200 | 1 / 0.2 million |
| Side project | 1,000 | 100 | 50 of $20 | 3,000 | 10 / 2 million |
| Launch | 20,000 | 2,000 | 1,000 of $30 | 40,000 | 200 / 40 million |

| Project | Pick, and its price | Demo | Side project | Launch | Sound |
|---|---|---|---|---|---|
| next-shadcn-dashboard-starter | Clerk Hobby: free up to 50,000 users and 100 teams | $0 | **$0** | $1,900.00 | yes, up to 100 teams |
| notion-clone | Clerk Hobby: the same | $0 | **$0** | $0 | yes |
| keeper.sh, cobudget | Stripe Payments with Billing: 3.6% + $0.30 a payment | $5.10 | **$51.00** | $1,380.00 | yes |
| expense.fyi, Worklenz | Amazon SES À la carte: $0.10 per 1,000 emails | $0.02 | **$0.30** | $4.00 | yes |
| sqlchat, screenshot-to-code | Mistral Ministral 3 (3B): $0.10 in and $0.10 out per million tokens | $0.12 | **$1.20** | $24.00 | yes |

| Project | Runner-up at side project size, and its price | Demo | Side project | Launch |
|---|---|---|---|---|
| next-shadcn-dashboard-starter, notion-clone | WorkOS AuthKit: free up to 1 million users | $0 | **$0** | $0 |
| keeper.sh | Creem: 3.9% + $0.40 a payment | $5.90 | **$59.00** | $1,570.00 |
| cobudget | PayPal Checkout: 3.49% + $0.49 a payment | $5.94 | **$59.40** | $1,537.00 |
| expense.fyi, Worklenz | Cloudflare Workers Paid: $5, then $0.35 per 1,000 emails past 3,000 | $5.00 | **$5.00** | $17.95 |
| sqlchat, screenshot-to-code | GPT-6 Luna: $0.10 in and $0.50 out per million tokens | $0.20 | **$2.00** | $40.00 |

At launch, next-shadcn-dashboard-starter needs Clerk's add-on for teams: $100 + 900 teams x $1 + 1,000 teams x $0.90 = $1,900.

We also worked out every bill in the eight reports from prices we typed in ourselves: 417 bills, and none differ. No listed plan that fits is cheaper than its pick at side project size.

**What changed since the first check**

- **keeper.sh** was not sound, because the report hid the question that matters. Today the project pays sales tax through Polar, and Stripe leaves that to the owner. The report now says that if the service must pay sales tax, the pick becomes Creem at $59.00.
- **sqlchat and screenshot-to-code** were not sound, because our list left out the cheapest model that fits. It is in the list now, and it wins with or without the question about training on your data.
- **next-shadcn-dashboard-starter** now counts teams. Before, the report showed $0 at launch, which was wrong. It now shows $1,900 for Clerk. Clerk and WorkOS both cost $0 at side project size, and Clerk wins because the project already uses it.

**What would change a pick.** We checked every such sentence, and all are right.

- **next-shadcn-dashboard-starter:** at 101 teams the pick becomes WorkOS at $0. We guess 100 teams, which is exactly where Clerk's free plan ends. If you expect more, look at WorkOS first.
- **Both login projects:** if passkeys or a second step are a must, the pick becomes WorkOS at $0. If companies must sign in with their own system, it becomes Clerk Pro at $25 for next-shadcn-dashboard-starter, and Google Identity Platform at $0 for notion-clone. Google's $0 covers the first 50 people who sign in that way.
- **Email:** at 100 emails a day, the pick becomes a free plan. For expense.fyi it is Resend Free. For Worklenz, Resend Free and Mailgun Free tie.
- **cobudget:** if the service must pay sales tax, nothing in our list fits any more.
- **AI models:** nothing we are unsure of changes the pick.

**We compare AI models by price, limits and stated features only.** We do not test how good their answers are, so try a model on your own work before you choose it.

Before you follow a pick:

- **Amazon SES does not send to real users until Amazon says yes.** A new account can send 200 emails a day, and only to addresses you have confirmed. Amazon's first reply can take [up to 96 hours](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html). The report says so.
- **Worklenz has a must for bounce messages.** Its code reads Amazon's format, so a move to another service needs new code.
- **Stripe's fee of 3.6% is for subscriptions.** It is 2.9%, plus 0.7% for Billing. Stripe takes the 0.7% on subscription payments only, and we count it on every payment.

## Explanations and setup tips

Code picks the tool. AI only writes a short explanation and one setup tip, and it can get them wrong. This is what the eight reports said.

**The keeper.sh, cobudget and Worklenz reports had a wrong or unproven sentence.** The same night we reworded the two Stripe notes, and told the AI that we do not know which plan a project is on. We checked the new notes on Stripe's pages. Those three projects have not been run again since, so we do not claim that their sentences are right now.

| Project | Result | What is wrong |
|---|---|---|
| next-shadcn-dashboard-starter | right | The tip puts two limits side by side, 20 members in a team and 100 teams, and is hard to follow |
| notion-clone | one part goes too far | It says passkeys, a second step and company sign-in "are not yet needed". They are open questions |
| keeper.sh | setup tip is false | The tip says to expect the 0.7% Billing fee on every payment. Stripe takes it on subscription payments only |
| cobudget | setup tip is false for this project | It says Connect costs $2 a month for each seller, plus 0.25% and $0.25 a payout. That is only when you set the sellers' fees yourself, as our note said. The AI left that out. cobudget [connects standard accounts](https://github.com/cobudget/cobudget/blob/fc667f08ca21df02d332fc719d5aac40441c99bc/ui/pages/api/stripe/connect-round.ts#L41), where Stripe charges the sellers and [the platform pays no such fee](https://stripe.com/connect/pricing) |
| Worklenz | one part has no proof | It calls the pick "a change of plan rather than a new tool". Worklenz does use Amazon SES, but its code does not show on which plan |
| expense.fyi, Worklenz | setup tip is true, but not the most useful | It is about choosing the À la carte plan. Asking Amazon for approval matters more, and only the summary says so |
| screenshot-to-code | setup tip is true, with an odd reason | The advice about training on your data is right |
| sqlchat | right | |

## Stories

No story search failed. But some stories were old or about something else, such as "Google Identity Platform launches" from 2015, and Stack Auth, a rival, under Clerk. They were saved before we fixed the search, and saved stories are replaced after a day. The new search asks for the last five years only. We have not seen its results in a report yet. Stories never affect a pick.

## Cost of a run

| Project | Before | After |
|---|---|---|
| next-shadcn-dashboard-starter | $0.0065 | $0.0938 |
| notion-clone | $0.0004 | $0.0004 |
| keeper.sh | $0.0119 | $0.0007 |
| cobudget | $0.0013 | $0.0003 |
| expense.fyi | $0.0002 | $0.0006 |
| Worklenz | $0.0003 | $0.0008 |
| sqlchat | $0.0007 | $0.0003 |
| screenshot-to-code | $0.0018 | $0.0009 |
| Middle value | $0.0010 | $0.0007 |
| Average | $0.0029 | $0.0122 |

A run costs more when a vendor's pages have to be read. When a project needs something that a vendor's pages never state, they are read again on every run. That is why next-shadcn-dashboard-starter costs about 9 cents: it needs teams, and Supabase Auth's pages do not state two facts about them. This is not fixed.
