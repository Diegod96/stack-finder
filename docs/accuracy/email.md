# Accuracy check: email services

We checked every email fact in the saved reports for `gokulkrishh/expense.fyi` and `Worklenz/worklenz` against the live vendor pages. The person who checked did not build this category.

This is the check from **before** the fixes. For the check after them, see [accuracy.md](../accuracy.md).

## 1. Totals

| Facts | Right | Wrong | Wrongly unknown | Could not check |
|---|---|---|---|---|
| 95 | 91 | 4 | 0 | 0 |

Checked on 2026-12-24.

Wrong facts marked verified: 4

Facts we show as unknown: 0

Sound picks: 2 of 2

The target of 0 wrong facts is missed. All four are Mailgun's. They come from two causes, and neither changes a pick or any bill at our three sizes.

## 2. Problems

| ID | Tool and plans | Fact | Our value | Vendor's value | Quote | Link | Date | Result | Cause |
|---|---|---|---|---|---|---|---|---|---|
| 30, 40 | mailgun: foundation | above.emails-more, up_to.emails-100k | the price changes at 100,000 emails | no such band: the rate goes with the plan size | "Foundation 50k $1.30" and "Foundation 100k $1.10" | [pricing](https://www.mailgun.com/pricing/), in the box that opens on "Extra emails" | 2026-12-24 | wrong | Cause A |
| 39 | mailgun: foundation | price.emails-more | $1.10 per 1,000 emails | $1.30. The $1.10 is for the Foundation 100k plan, which costs $75 | "Foundation 100k $1.10" | [pricing](https://www.mailgun.com/pricing/), same box | 2026-12-24 | wrong | Cause A: price of another plan |
| 47 | mailgun: free | past.emails | cutoff | not stated for the 3,000 a month | "Mailgun stops sending until the next day or you upgrade to a paid plan." | [guide](https://help.mailgun.com/hc/en-us/articles/43583501539355-Mailgun-Integration-Guide-Replit-AI-Powered-Email-Setup) | 2026-12-24 | wrong | Cause B: the quote does not prove it |

### Cause A: Mailgun Foundation's extra emails are not bands (30, 39, 40)

Two official pages disagree, and we showed one of them as verified.

- **For our reading:** the [help page](https://help.mailgun.com/hc/en-us/articles/6745531451547-What-happens-if-I-send-more-emails-than-my-monthly-plan-provides) says the rate follows "how many messages your account has sent so far during the month".
- **Against it:** the price page names a plan beside each rate. It writes real bands another way: extra validations are "First 5k $1.20", then "Next 45k $0.80". The help table also fits plan sizes, because it says "N/A" for sizes a plan is not sold in.
- The help page says the control panel is "the final source". We cannot see it without an account.

**Effect:** none at 200, 3,000 or 40,000 emails, all within the 50,000 included. At 200,000, the top of our launch range, we would say $210. By plan size it is $35 + (150 x $1.30) = **$230**, or **$185** on Foundation 100k: $75 + (100 x $1.10).

**What to change:** in `api/src/stack_finder/prices/lists/email.toml`, give Foundation 50k one extra price, $1.30, and add Foundation 100k at $75 with $1.10. The label on row 38, "up to 100,000", goes too. Its $1.30 is right.

### Cause B: a daily rule used for a monthly limit (47)

The guide's free tier is "100 emails/day", so "until the next day" is about that limit. It proves row 48, not row 47. We found no page that says what happens at 3,000 in a month. We looked at the price page, the Free plan page, the extra emails page, the custom message limit page and the pay-as-you-go page.

**Effect:** small. 100 a day is at most 3,100 in a month, so the daily limit nearly always comes first.

**What to change:** leave the monthly `past` without a value and add a note.

### Right, but the report can still mislead

- **Amazon SES limits for new accounts (5, 9, 10).** Our note is true, but it has no quote or link. The proof is on a [page that is not in our source list](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html). The plan is also marked as fitting 200 emails a day with no limit shown. See part 4.
- **Postmark needs approval too.** "[Until your account is approved, you won't be able to send to any email address outside the domains you've added to your account and verified.](https://postmarkapp.com/support/article/1084-how-does-the-account-approval-process-work)" We say this for Amazon and not for Postmark.
- **Cloudflare Email Sending is in beta.** Its [overview](https://developers.cloudflare.com/email-service/) marks it "Beta". We cite that page and do not say so. Its unknown daily limit is only in a note.
- **Amazon's $0.12 a GB (5, 9).** The price table says "attachment data", but Amazon's own examples charge the whole message. At their 32 KB an email, that adds $0.01 at 3,000 emails and $0.15 at 40,000.
- **Postmark's "this cannot be turned off" (55, 65).** True, but the proof is on [another page](https://postmarkapp.com/support/article/1285-pricing-billing-faq): "it is not possible to disable the sending of Additional emails".
- **Mailgun's "Extra usage cannot be deactivated" (26, 35).** True, but a [custom message limit](https://help.mailgun.com/hc/en-us/articles/4402611589915-Configuring-the-account-custom-message-limit) can stop all sending at a number you choose.

### Plans behind the sliders

**Postmark: yes, one is cheaper.** Its prices for each size are in a [plain text page](https://postmarkapp.com/pricing.txt) that our reader can load, and that its price page links to.

| Plan for 40,000 emails | Sum | Bill |
|---|---|---|
| Basic 10,000 (what we show) | $15 + (30 x $1.80) | $69.00 |
| **Basic 50,000** | fixed | **$55.00** |
| Pro 10,000 (what we show) | $16.50 + (30 x $1.30) | $55.50 |
| Pro 50,000 | fixed | $60.50 |

So Basic is shown $14 too high at launch size. Postmark Free should grow into Basic 50,000 at $55.00, not Pro at $55.50. The notes on rows 57 and 67 are true, but the prices can be read. Add the 50,000 and 125,000 plans.

**Mailgun: no, not at launch size.** Basic has one size, and Foundation 50k at $35 is what we show. Foundation 100k at $75 only helps at about 81,000 emails or more.

Neither changes a pick: Amazon SES costs $4.00 at that size.

## 3. Project needs

"Right" for an unknown means the code does not need it today, we asked instead of guessing, and what we said is true.

| Project | Need | We said | The code says | File and line (link at the commit we read) | Result |
|---|---|---|---|---|---|
| expense.fyi | Sends over SMTP | unknown, "No use of SMTP was seen." | No. It sends through Resend's API | [lib/email.ts:3](https://github.com/gokulkrishh/expense.fyi/blob/d0396e976b95a85d064ae166105c1582fbe93e56/lib/email.ts#L3) | right |
| expense.fyi | Tells the app when an email bounces | unknown | No. Nothing listens for bounces | None | right |
| expense.fyi | Receives email | unknown | No. Feedback is sent to the owner, with the user's address to reply to | [app/api/feedback/route.ts:16](https://github.com/gokulkrishh/expense.fyi/blob/d0396e976b95a85d064ae166105c1582fbe93e56/app/api/feedback/route.ts#L16) | right |
| expense.fyi | Newsletters and other marketing email | unknown | No. Every email follows something a user did, or a limit they reached | [lib/auth.ts:52](https://github.com/gokulkrishh/expense.fyi/blob/d0396e976b95a85d064ae166105c1582fbe93e56/lib/auth.ts#L52) | right |
| expense.fyi | Monthly budget | unknown | The code cannot say | None | right |
| Worklenz | Sends over SMTP | must | Yes. SMTP is what its example settings and README use. It can also send through Amazon's API, which the code picks when nothing is set | [src/shared/email.ts:110](https://github.com/Worklenz/worklenz/blob/465ab6ca3ca523a0eda139b1f5cd78ad0f16326c/worklenz-backend/src/shared/email.ts#L110), [.env.example:154](https://github.com/Worklenz/worklenz/blob/465ab6ca3ca523a0eda139b1f5cd78ad0f16326c/.env.example#L154) | right |
| Worklenz | Tells the app when an email bounces | must | Yes. It saves bounced addresses and skips them later. It only reads Amazon's format | [src/controllers/aws-ses-controller.ts:17](https://github.com/Worklenz/worklenz/blob/465ab6ca3ca523a0eda139b1f5cd78ad0f16326c/worklenz-backend/src/controllers/aws-ses-controller.ts#L17), [src/shared/email.ts:419](https://github.com/Worklenz/worklenz/blob/465ab6ca3ca523a0eda139b1f5cd78ad0f16326c/worklenz-backend/src/shared/email.ts#L419) | right |
| Worklenz | Receives email | unknown | Not today. It has an address for replies, but the code there does nothing | [src/controllers/aws-ses-controller.ts:54](https://github.com/Worklenz/worklenz/blob/465ab6ca3ca523a0eda139b1f5cd78ad0f16326c/worklenz-backend/src/controllers/aws-ses-controller.ts#L54) | right |
| Worklenz | Newsletters and other marketing email | unknown | None seen. Its digests are about the user's own tasks, and can be turned off | [src/services/digest-unsubscribe.ts:5](https://github.com/Worklenz/worklenz/blob/465ab6ca3ca523a0eda139b1f5cd78ad0f16326c/worklenz-backend/src/services/digest-unsubscribe.ts#L5) | right |
| Worklenz | Monthly budget | unknown | The code cannot say | None | right |

**Missed needs:** none that we compare. We did find that expense.fyi uses Resend and that Worklenz uses Amazon SES.

**Unused fact:** expense.fyi sends an email at each sign-up and each sign-in by email ([signup](https://github.com/gokulkrishh/expense.fyi/blob/d0396e976b95a85d064ae166105c1582fbe93e56/app/api/auth/signup/route.ts#L38), [signin](https://github.com/gokulkrishh/expense.fyi/blob/d0396e976b95a85d064ae166105c1582fbe93e56/app/api/auth/signin/route.ts#L57)). Without email, nobody can get in that way.

## 4. Picks

Both projects get the same pick, Amazon SES À la carte, and the same runner-up, Cloudflare Workers Paid. Our sums are right at all three sizes.

| Size | Emails | Amazon SES À la carte | Cloudflare Workers Paid |
|---|---|---|---|
| Demo | 200 | 0.2 x $0.10 = **$0.02** | **$5.00** |
| Side project | 3,000 | 3 x $0.10 = **$0.30** | **$5.00** (3,000 included) |
| Launch | 40,000 | 40 x $0.10 = **$4.00** | $5 + (37 x $0.35) = **$17.95** |

Amazon SES Essentials is really second ($0.48), but it is the same tool, so naming Cloudflare is fair. In demo size, Resend Free and Mailgun Free cost $0, which is less than Amazon.

### Can a new Amazon account send 200 emails a day to users?

**No, not until Amazon approves it.** A new account "can only send mail **to** verified email addresses and domains" and "a maximum of 200 messages per 24-hour period" ([Amazon](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html)). So it could not email one real user. You must ask for production access, in each AWS region. Amazon gives a first reply within 96 hours and can ask for more. After that you can email anyone, up to a daily limit Amazon sets for you. The docs do not promise a number, so check it before a launch at 3,000 a day.

### expense.fyi: sound, once Amazon approves the account

- **Why:** it is the cheapest plan that fits, and no need rules it out.
- **What the report should add:** the project already uses Resend. At 100 emails a day or fewer, Resend Free costs $0 and needs no code change. Moving to Amazon means changing eight places that send email.
- **Flip: right.** "At 100 emails in one day instead of 200 emails, the pick becomes Resend Free." 3,000 a month is exactly Resend's limit. Mailgun Free also costs $0, and Resend wins because the project uses it.
- **Summary: right.** $0.30 a month.
- **AI text: wrong in one sentence, unclear in another.**
  - "The project has no confirmed need for email yet, so this price is a low estimate." Both halves are false. The project sends email, and the price comes from the size, not from the needs.
  - "The on-demand plan" is not a name Amazon or our table uses. It is "À la carte".
  - **Cause:** `_decision_facts` in `api/src/stack_finder/ai/explain.py` sends the needs, all unknown here, but not the tools the project already uses. **Fix:** send those too, and tell the AI that an unknown need does not mean the project does without this kind of tool.

### Worklenz: sound, once Amazon approves the account

- **Why:** cheapest, meets both musts, and the app already reads Amazon's bounce messages. The runner-up would need new code, because Cloudflare puts bounces in a queue.
- **Flip: right.** At 100 emails a day, Mailgun Free and Resend Free both cost $0, and both have SMTP and webhooks. The app's bounce code would have to change for either.
- **Summary and AI text: right,** and useful for this project.

### Setup tips

Both tell people to switch to À la carte, which is true and matters: new accounts "[will start on the Essentials plan](https://aws.amazon.com/ses/pricing/)". Three things to fix:

- They say "until Amazon approves your request", but not that you must **ask for production access**, or that it can take 96 hours.
- The link opens the price page. It proves the switch, not the 200 a day or the verified addresses.
- Worklenz's tip to connect Amazon SNS is right. It also needs `AWS_SNS_TOPIC_ARNS` set, or the app refuses every bounce message ([.env.template](https://github.com/Worklenz/worklenz/blob/465ab6ca3ca523a0eda139b1f5cd78ad0f16326c/worklenz-backend/.env.template#L117)).

### Stories

We judged these by title, and opened some of the links.

- **Missing Cloudflare stories: a failed load.** Worklenz shows three. expense.fyi, run 20 seconds earlier, shows none. A search that finds nothing is saved for 24 hours, so Worklenz would also have shown none. The first search must have failed. `api/src/stack_finder/stories/hn.py` only writes that to the log. The page should say the stories could not be loaded.
- **About another tool:** "Wraps" is listed under Resend but runs on Amazon SES. "Postal" is a rival of Mailgun. "Send email via Amazon SES and Sendgrid from your Google Sheets" is about an add-on. **Cause:** a title only has to name the tool.
- **Out of date:** "Mailgun lowers free-tier API from 10k to 625 emails per month" is from 2020, and sits beside our 3,000. "Mailgun Becomes an Independent Company" is from 2017. Mailgun now calls itself "Sinch Mailgun".
- **Broken link:** the MailChimp and Amazon SES story gave "400 Bad Request". Its address ends in a bare `%`.

## 5. All facts

| ID | Tool and plans | Fact | Our value | Vendor's value | Quote | Link | Date | Result |
|---|---|---|---|---|---|---|---|---|
| 1 | amazon-ses: a-la-carte, essentials | feature.email_webhooks | true | true | "Amazon SES can notify you of bounce or complaint events in three ways: by sending a notification email, by notifying an Amazon SNS topic, or by publishing sending events." | [page](https://docs.aws.amazon.com/ses/latest/dg/monitor-sending-activity-using-notifications.html) | 2026-12-24 | right |
| 2 | amazon-ses: a-la-carte, essentials | feature.inbound_email | true | true | "you can also configure SES to receive email on behalf of one or more of your domains" | [page](https://docs.aws.amazon.com/ses/latest/dg/receiving-email.html) | 2026-12-24 | right |
| 3 | amazon-ses: a-la-carte, essentials | feature.marketing_email | true | true | "Whether you use an email software to send transactional emails, marketing emails, or newsletter emails, you pay only for what you use." | [page](https://aws.amazon.com/ses/) | 2026-12-24 | right |
| 4 | amazon-ses: a-la-carte, essentials | feature.smtp | true | true | "Send transactional and marketing email at scale using the SES API, SMTP interface, or an AWS SDK." and "You need Amazon SES SMTP credentials to access the SES SMTP interface." | [page 1](https://aws.amazon.com/ses/pricing/), [page 2](https://docs.aws.amazon.com/ses/latest/dg/smtp-credentials.html) | 2026-12-24 | right |
| 5 | amazon-ses: a-la-carte | price.emails (Emails) | $0.10 per 1,000 emails | $0.10 per 1,000 emails | "Outbound email $0.10 / 1,000 emails" and "With Amazon SES à la carte pricing, you pay only for what you use with no minimum fees or mandatory service usage." | [page](https://aws.amazon.com/ses/pricing/) | 2026-12-24 | right |
| 6 | amazon-ses: essentials | above.emails-100m (Emails, 10 to 100 million) | 10,000,000 | 10,000,000 | "10 – 100M emails / month" | [page](https://aws.amazon.com/ses/pricing/) | 2026-12-24 | right |
| 7 | amazon-ses: essentials | above.emails-more (Emails, past 100 million) | 100,000,000 | 100,000,000 | "> 100M emails / month" | [page](https://aws.amazon.com/ses/pricing/) | 2026-12-24 | right |
| 8 | amazon-ses: essentials | price.emails-100m (Emails, 10 to 100 million) | $0.14 per 1,000 emails | $0.14 per 1,000 emails | "10 – 100M emails / month $0.14 per 1,000 emails" | [page](https://aws.amazon.com/ses/pricing/) | 2026-12-24 | right |
| 9 | amazon-ses: essentials | price.emails-10m (Emails, up to 10 million) | $0.16 per 1,000 emails | $0.16 per 1,000 emails | "0 – 10M emails1 / month $0.16 per 1,000 emails2" | [page](https://aws.amazon.com/ses/pricing/) | 2026-12-24 | right |
| 10 | amazon-ses: essentials | price.emails-more (Emails, past 100 million) | $0.11 per 1,000 emails | $0.11 per 1,000 emails | "> 100M emails / month $0.11 per 1,000 emails" | [page](https://aws.amazon.com/ses/pricing/) | 2026-12-24 | right |
| 11 | amazon-ses: essentials | up_to.emails-100m (Emails, 10 to 100 million) | 100,000,000 | 100,000,000 | "10 – 100M emails / month" | [page](https://aws.amazon.com/ses/pricing/) | 2026-12-24 | right |
| 12 | amazon-ses: essentials | up_to.emails-10m (Emails, up to 10 million) | 10,000,000 | 10,000,000 | "0 – 10M emails1 / month" | [page](https://aws.amazon.com/ses/pricing/) | 2026-12-24 | right |
| 13 | cloudflare-email: workers-paid | feature.email_webhooks | true | true | "Email Sending publishes bounce and complaint events." and "can publish structured events to a queue, which you can then consume with Workers or HTTP pull consumers" | [page 1](https://developers.cloudflare.com/email-service/examples/email-sending/sync-recipient-records/), [page 2](https://developers.cloudflare.com/email-service/reference/event-subscriptions/) | 2026-12-24 | right |
| 14 | cloudflare-email: workers-paid | feature.inbound_email | true | true | "Email Routing processes incoming emails with Workers or forwards them to destination addresses." | [page](https://developers.cloudflare.com/email-service/) | 2026-12-24 | right |
| 15 | cloudflare-email: workers-paid | feature.marketing_email | false | false | "Can I use Email Service for marketing emails? No. Email Service supports transactional email only." | [page](https://developers.cloudflare.com/email-service/reference/faq/) | 2026-12-24 | right |
| 16 | cloudflare-email: workers-paid | feature.smtp | true | true | "Cloudflare Email Service exposes an authenticated SMTP submission endpoint so you can send emails from any application" | [page](https://developers.cloudflare.com/email-service/api/send-emails/smtp/) | 2026-12-24 | right |
| 17 | cloudflare-email: workers-paid | limit.emails | 3,000 | 3,000 | "Workers Paid 3,000 included per month, then $0.35 per 1,000 emails" | [page](https://developers.cloudflare.com/email-service/platform/pricing/) | 2026-12-24 | right |
| 18 | cloudflare-email: workers-paid | past.emails | pay_as_you_go | pay_as_you_go | "Workers Paid 3,000 included per month, then $0.35 per 1,000 emails" | [page](https://developers.cloudflare.com/email-service/platform/pricing/) | 2026-12-24 | right |
| 19 | cloudflare-email: workers-paid | price.base (Workers Paid plan) | $5.00 a month | $5.00 a month | "The Workers Paid plan includes Workers, Pages Functions, Workers KV, Hyperdrive, and Durable Objects usage for a minimum charge of $5 USD per month for an account." and "Sending to any other recipient requires the Workers Paid plan." | [page 1](https://developers.cloudflare.com/workers/platform/pricing/), [page 2](https://developers.cloudflare.com/email-service/platform/pricing/) | 2026-12-24 | right |
| 20 | cloudflare-email: workers-paid | price.emails (Extra emails) | $0.35 per 1,000 emails | $0.35 per 1,000 emails | "Workers Paid 3,000 included per month, then $0.35 per 1,000 emails" | [page](https://developers.cloudflare.com/email-service/platform/pricing/) | 2026-12-24 | right |
| 21 | mailgun: basic | feature.email_webhooks | true | true | "Basic Starting at $15/mo 10,000 emails/mo included Get started Features include: No daily email limit Monthly email overage options RESTful email APIs and SMTP relay 1 custom sending domain Tracking, analytics, and webhooks" and "permanent_fail Mailgun could not deliver the email to the recipient email server due to a permanent failure" | [page 1](https://www.mailgun.com/pricing/), [page 2](https://documentation.mailgun.com/docs/mailgun/user-manual/webhooks/webhooks) | 2026-12-24 | right |
| 22 | mailgun: basic | feature.inbound_email | true | true | "Basic Starting at $15/mo 10,000 emails/mo included Get started Features include: No daily email limit Monthly email overage options RESTful email APIs and SMTP relay 1 custom sending domain Tracking, analytics, and webhooks 1 API key Email analytics and reporting Customizable dashboardNew 1 day log retention 5 inbound routes" | [page](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 23 | mailgun: basic, foundation, free | feature.marketing_email | true | true | "Mailgun has a variety of features for companies in need of sending email newsletters." | [page](https://www.mailgun.com/solutions/email-newsletter-service/) | 2026-12-24 | right |
| 24 | mailgun: basic | feature.smtp | true | true | "Basic Starting at $15/mo 10,000 emails/mo included Get started Features include: No daily email limit Monthly email overage options RESTful email APIs and SMTP relay" | [page](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 25 | mailgun: basic | limit.emails | 10,000 | 10,000 | "Basic Starting at $15/mo 10,000 emails/mo included" | [page](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 26 | mailgun: basic | past.emails | pay_as_you_go | pay_as_you_go | "Additional email charges will be automatically billed when your plan renews." and "Extra usage cannot be deactivated." | [page](https://help.mailgun.com/hc/en-us/articles/6745531451547-What-happens-if-I-send-more-emails-than-my-monthly-plan-provides) | 2026-12-24 | right |
| 27 | mailgun: basic | price.base (Basic) | $15.00 a month | $15.00 a month | "Basic Starting at $15/mo 10,000 emails/mo included" | [page](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 28 | mailgun: basic | price.daily (Emails in one day) | $0.00 (no daily limit) | $0.00 (no daily limit) | "Basic Starting at $15/mo 10,000 emails/mo included Get started Features include: No daily email limit" | [page](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 29 | mailgun: basic | price.emails (Extra emails) | $1.80 per 1,000 emails | $1.80 per 1,000 emails | "Per 1,000 messages Plan: Basic Plan: Foundation Plan: Scale" and "10,000 $1.80 N/A N/A" | [page](https://help.mailgun.com/hc/en-us/articles/6745531451547-What-happens-if-I-send-more-emails-than-my-monthly-plan-provides) | 2026-12-24 | right |
| 30 | mailgun: foundation | above.emails-more (Extra emails, past 100,000) | 100,000 | no such band: the rate goes with the plan size | "100,000 $1.80 $1.10 $1.10" and "based on your sending volume tier, i.e. how many messages your account has sent so far during the month" | [page](https://help.mailgun.com/hc/en-us/articles/6745531451547-What-happens-if-I-send-more-emails-than-my-monthly-plan-provides) | 2026-12-24 | wrong |
| 31 | mailgun: foundation | feature.email_webhooks | true | true | "Foundation Free for 1 month, then $35/mo 50,000 emails/mo included Start free trial Everything on Basic plus... Full access to our RESTful email APIs and SMTP relays 1,000 custom sending domains Email template builder and API Tracking, analytics, and webhooks" and "permanent_fail Mailgun could not deliver the email to the recipient email server due to a permanent failure" | [page 1](https://www.mailgun.com/pricing/), [page 2](https://documentation.mailgun.com/docs/mailgun/user-manual/webhooks/webhooks) | 2026-12-24 | right |
| 32 | mailgun: foundation | feature.inbound_email | true | true | "Foundation Free for 1 month, then $35/mo 50,000 emails/mo included Start free trial Everything on Basic plus... Full access to our RESTful email APIs and SMTP relays 1,000 custom sending domains Email template builder and API Tracking, analytics, and webhooks 5 days log retention 1 day message retention Full access to inbound routing" | [page](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 33 | mailgun: foundation | feature.smtp | true | true | "Foundation Free for 1 month, then $35/mo 50,000 emails/mo included Start free trial Everything on Basic plus... Full access to our RESTful email APIs and SMTP relays" | [page](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 34 | mailgun: foundation | limit.emails | 50,000 | 50,000 | "Foundation Free for 1 month, then $35/mo 50,000 emails/mo included" | [page](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 35 | mailgun: foundation | past.emails | pay_as_you_go | pay_as_you_go | "Additional email charges will be automatically billed when your plan renews." and "Extra usage cannot be deactivated." | [page](https://help.mailgun.com/hc/en-us/articles/6745531451547-What-happens-if-I-send-more-emails-than-my-monthly-plan-provides) | 2026-12-24 | right |
| 36 | mailgun: foundation | price.base (Foundation) | $35.00 a month | $35.00 a month | "Foundation Free for 1 month, then $35/mo 50,000 emails/mo included" | [page](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 37 | mailgun: foundation | price.daily (Emails in one day) | $0.00 (no daily limit) | $0.00 (no daily limit) | "Foundation Free for 1 month, then $35/mo 50,000 emails/mo included Start free trial Everything on Basic plus..." and "Basic Starting at $15/mo 10,000 emails/mo included Get started Features include: No daily email limit" | [page](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 38 | mailgun: foundation | price.emails-100k (Extra emails, up to 100,000) | $1.30 per 1,000 emails | $1.30 per 1,000 emails | "Per 1,000 messages Plan: Basic Plan: Foundation Plan: Scale" and "50,000 $1.80 $1.30 N/A" | [page](https://help.mailgun.com/hc/en-us/articles/6745531451547-What-happens-if-I-send-more-emails-than-my-monthly-plan-provides) | 2026-12-24 | right |
| 39 | mailgun: foundation | price.emails-more (Extra emails, past 100,000) | $1.10 per 1,000 emails | $1.10 is for the Foundation 100k plan ($75). Foundation 50k is $1.30 | "Per 1,000 messages Plan: Basic Plan: Foundation Plan: Scale" and "100,000 $1.80 $1.10 $1.10" | [page](https://help.mailgun.com/hc/en-us/articles/6745531451547-What-happens-if-I-send-more-emails-than-my-monthly-plan-provides) | 2026-12-24 | wrong |
| 40 | mailgun: foundation | up_to.emails-100k (Extra emails, up to 100,000) | 100,000 | no such band: the rate goes with the plan size | "100,000 $1.80 $1.10 $1.10" and "based on your sending volume tier, i.e. how many messages your account has sent so far during the month" | [page](https://help.mailgun.com/hc/en-us/articles/6745531451547-What-happens-if-I-send-more-emails-than-my-monthly-plan-provides) | 2026-12-24 | wrong |
| 41 | mailgun: free | feature.email_webhooks | true | true | "Free Test us out for $0/mo 3,000 emails/mo included Try for free Features include: 100 emails per day Ticket support RESTful email APIs and SMTP relay 1 custom sending domain Tracking, analytics, and webhooks" and "permanent_fail Mailgun could not deliver the email to the recipient email server due to a permanent failure" | [page 1](https://www.mailgun.com/pricing/), [page 2](https://documentation.mailgun.com/docs/mailgun/user-manual/webhooks/webhooks) | 2026-12-24 | right |
| 42 | mailgun: free | feature.inbound_email | true | true | "Free Test us out for $0/mo 3,000 emails/mo included Try for free Features include: 100 emails per day Ticket support RESTful email APIs and SMTP relay 1 custom sending domain Tracking, analytics, and webhooks 1 API key Email analytics and reporting 1 day log retention 1 inbound route" | [page](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 43 | mailgun: free | feature.smtp | true | true | "Free Test us out for $0/mo 3,000 emails/mo included Try for free Features include: 100 emails per day Ticket support RESTful email APIs and SMTP relay" | [page](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 44 | mailgun: free | first_paid_price | $15.00 a month | $15.00 a month | "Basic Starting at $15/mo 10,000 emails/mo included" | [page](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 45 | mailgun: free | limit.emails | 3,000 | 3,000 | "Free Test us out for $0/mo 3,000 emails/mo included" | [page](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 46 | mailgun: free | limit.emails_per_day | 100 | 100 | "Mailgun's Free plan requires no credit card and offers the following: 100 messages per day" and "Free Test us out for $0/mo 3,000 emails/mo included Try for free Features include: 100 emails per day" | [page 1](https://help.mailgun.com/hc/en-us/articles/203068914-What-does-the-Free-plan-offer), [page 2](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 47 | mailgun: free | past.emails | cutoff | not stated for the month. The quote is about the day | "What if I exceed the free tier limit? Mailgun stops sending until the next day or you upgrade to a paid plan." | [page](https://help.mailgun.com/hc/en-us/articles/43583501539355-Mailgun-Integration-Guide-Replit-AI-Powered-Email-Setup) | 2026-12-24 | wrong |
| 48 | mailgun: free | past.emails_per_day | cutoff | cutoff | "What if I exceed the free tier limit? Mailgun stops sending until the next day or you upgrade to a paid plan." | [page](https://help.mailgun.com/hc/en-us/articles/43583501539355-Mailgun-Integration-Guide-Replit-AI-Powered-Email-Setup) | 2026-12-24 | right |
| 49 | mailgun: free | price.base (Free) | $0.00 a month | $0.00 a month | "Free Test us out for $0/mo 3,000 emails/mo included" | [page](https://www.mailgun.com/pricing/) | 2026-12-24 | right |
| 50 | postmark: basic, free, pro | feature.email_webhooks | true | true | "A bounce webhook will push a JSON event to your application right after Postmark processes the bounce report." | [page](https://postmarkapp.com/developer/webhooks/bounce-webhook) | 2026-12-24 | right |
| 51 | postmark: basic | feature.inbound_email | false | false | "Need inbound processing? Jump to 50k plan at $60.50/month" and "Pro features at 10K volume: was $60.50/month, now $16.50/month" and "The Basic tier remains unchanged at $15/month for 10,000 emails." | [page](https://postmarkapp.com/blog/new-we-made-pro-and-platform-tier-features-accessible-to-lower-volume-email-plans) | 2026-12-24 | right |
| 52 | postmark: basic, free, pro | feature.marketing_email | true | true | "Can I send bulk marketing email through Postmark? Yes you can!" | [page](https://postmarkapp.com/pricing) | 2026-12-24 | right |
| 53 | postmark: basic, free, pro | feature.smtp | true | true | "With SMTP access at your disposal, you can simply change a configuration setting in your application and instantly switch delivery to Postmark." | [page](https://postmarkapp.com/developer/user-guide/send-email-with-smtp) | 2026-12-24 | right |
| 54 | postmark: basic | limit.emails | 10,000 | 10,000 | "$15.00/mo For solo developers and smaller teams Starting at 10,000 emails/month." | [page](https://postmarkapp.com/pricing) | 2026-12-24 | right |
| 55 | postmark: basic | past.emails | pay_as_you_go | pay_as_you_go | "Your service will continue working if you send/receive more than your limit, and you'll be charged overages for the additional emails you use in your next month's bill." | [page](https://postmarkapp.com/support/article/1107-how-does-monthly-pricing-work) | 2026-12-24 | right |
| 56 | postmark: basic | price.base (Basic) | $15.00 a month | $15.00 a month | "$15.00/mo For solo developers and smaller teams Starting at 10,000 emails/month." | [page](https://postmarkapp.com/pricing) | 2026-12-24 | right |
| 57 | postmark: basic | price.emails (Extra emails) | $1.80 per 1,000 emails | $1.80 per 1,000 emails | "Starting at 10,000 emails/month. Extra emails @ $1.80 / 1,000" | [page](https://postmarkapp.com/pricing) | 2026-12-24 | right |
| 58 | postmark: free | feature.inbound_email | true | true | "Our free trial includes up to 100 inbound emails per month" and "Do you offer a free trial? All new accounts start off on our free developer plan with 100 emails per month." | [page 1](https://postmarkapp.com/blog/announcing-the-postmark-challenge-inbox-innovators), [page 2](https://postmarkapp.com/pricing) | 2026-12-24 | right |
| 59 | postmark: free | first_paid_price | $15.00 a month | $15.00 a month | "The Basic tier remains unchanged at $15/month for 10,000 emails." | [page](https://postmarkapp.com/blog/new-we-made-pro-and-platform-tier-features-accessible-to-lower-volume-email-plans) | 2026-12-24 | right |
| 60 | postmark: free | limit.emails | 100 | 100 | "100 emails/month. No overages allowed in this plan." | [page](https://postmarkapp.com/pricing) | 2026-12-24 | right |
| 61 | postmark: free | past.emails | cutoff | cutoff | "We offer a Free Developer plan that is limited to 100 emails a month with no monthly overages allowed." | [page](https://postmarkapp.com/support/article/1107-how-does-monthly-pricing-work) | 2026-12-24 | right |
| 62 | postmark: free | price.base (Free) | $0.00 a month | $0.00 a month | "$0.00/mo Test your integration with 100 emails/month" | [page](https://postmarkapp.com/pricing) | 2026-12-24 | right |
| 63 | postmark: pro | feature.inbound_email | true | true | "10K Pro ($16.50/month) - For startups and small businesses 10,000 emails included Up to 6 users Up to 10 servers and 30 streams Inbound email processing" | [page](https://postmarkapp.com/updates/pro-and-platform-tier-features-now-accessible-to-lower-volume-plans) | 2026-12-24 | right |
| 64 | postmark: pro | limit.emails | 10,000 | 10,000 | "$16.50/mo For start-ups and small businesses Starting at 10,000 emails/month." | [page](https://postmarkapp.com/pricing) | 2026-12-24 | right |
| 65 | postmark: pro | past.emails | pay_as_you_go | pay_as_you_go | "Your service will continue working if you send/receive more than your limit, and you'll be charged overages for the additional emails you use in your next month's bill." | [page](https://postmarkapp.com/support/article/1107-how-does-monthly-pricing-work) | 2026-12-24 | right |
| 66 | postmark: pro | price.base (Pro) | $16.50 a month | $16.50 a month | "$16.50/mo For start-ups and small businesses Starting at 10,000 emails/month." | [page](https://postmarkapp.com/pricing) | 2026-12-24 | right |
| 67 | postmark: pro | price.emails (Extra emails) | $1.30 per 1,000 emails | $1.30 per 1,000 emails | "Starting at 10,000 emails/month. Extra emails @ $1.30 / 1,000" | [page](https://postmarkapp.com/pricing) | 2026-12-24 | right |
| 68 | resend: free, pro-100k, pro-50k, scale-100k | feature.email_webhooks | true | true | "All plans include: RESTful API, SMTP relay, official SDKs, inbound emails, batch sending, open & link tracking, React Email, multi-region, DKIM/SPF/DMARC, webhooks" and "Received when an email bounces. Event triggered whenever the recipient's mail server permanently rejected the email." | [page 1](https://resend.com/pricing), [page 2](https://resend.com/docs/webhooks/emails/bounced) | 2026-12-24 | right |
| 69 | resend: free, pro-100k, pro-50k, scale-100k | feature.inbound_email | true | true | "All plans include: RESTful API, SMTP relay, official SDKs, inbound emails" and "Each received email counts towards your transactional emails quota." | [page](https://resend.com/pricing) | 2026-12-24 | right |
| 70 | resend: free, pro-100k, pro-50k, scale-100k | feature.marketing_email | true | true | "Can I send my newsletter through the /emails API instead of Broadcasts? Yes. A newsletter can be sent through the /emails API, or through the /broadcasts API" | [page](https://resend.com/pricing) | 2026-12-24 | right |
| 71 | resend: free, pro-100k, pro-50k, scale-100k | feature.smtp | true | true | "All plans include: RESTful API, SMTP relay" | [page](https://resend.com/pricing) | 2026-12-24 | right |
| 72 | resend: free | first_paid_price | $20.00 a month | $20.00 a month | "Pro $20/mo 50,000 $0.90" | [page](https://resend.com/pricing) | 2026-12-24 | right |
| 73 | resend: free | limit.emails | 3,000 | 3,000 | "Transactional emails: daily email quota of 100 emails/day and 3,000 emails/month. This quota includes both sent and received emails." | [page](https://resend.com/docs/knowledge-base/account-quotas-and-limits) | 2026-12-24 | right |
| 74 | resend: free | limit.emails_per_day | 100 | 100 | "Transactional emails: daily email quota of 100 emails/day and 3,000 emails/month. This quota includes both sent and received emails." | [page](https://resend.com/docs/knowledge-base/account-quotas-and-limits) | 2026-12-24 | right |
| 75 | resend: free | past.emails | cutoff | cutoff | "When a quota stops a send, the API returns a `429` error with `daily_quota_exceeded` or `monthly_quota_exceeded`. Resend doesn't queue or retry that email." | [page](https://resend.com/docs/knowledge-base/account-quotas-and-limits) | 2026-12-24 | right |
| 76 | resend: free | past.emails_per_day | cutoff | cutoff | "When a quota stops a send, the API returns a `429` error with `daily_quota_exceeded` or `monthly_quota_exceeded`. Resend doesn't queue or retry that email." | [page](https://resend.com/docs/knowledge-base/account-quotas-and-limits) | 2026-12-24 | right |
| 77 | resend: free | price.base (Free) | $0.00 a month | $0.00 a month | "Free $0/mo 3,000" | [page](https://resend.com/pricing) | 2026-12-24 | right |
| 78 | resend: pro-100k | limit.emails | 100,000 | 100,000 | "Pro $35/mo 100,000 $0.90" and "Transactional Email plans are based on the number of emails sent and received each month." | [page 1](https://resend.com/pricing), [page 2](https://resend.com/docs/knowledge-base/what-is-resend-pricing) | 2026-12-24 | right |
| 79 | resend: pro-100k | past.emails | pay_as_you_go | pay_as_you_go | "With pay-as-you-go pricing, you can continue sending beyond your monthly quota and only pay for what you use." and "Overages are off until a team admin turns on Transactional pay-as-you-go on the Usage page. While they are off, sending stops at your monthly quota until the next billing cycle." | [page 1](https://resend.com/pricing), [page 2](https://resend.com/docs/knowledge-base/account-quotas-and-limits) | 2026-12-24 | right |
| 80 | resend: pro-100k | price.base (Pro) | $35.00 a month | $35.00 a month | "Pro $35/mo 100,000 $0.90" | [page](https://resend.com/pricing) | 2026-12-24 | right |
| 81 | resend: pro-100k | price.daily (Emails in one day) | $0.00 (no daily limit) | $0.00 (no daily limit) | "Paid plans have no daily sending limit" | [page](https://resend.com/docs/knowledge-base/what-is-resend-pricing) | 2026-12-24 | right |
| 82 | resend: pro-100k | price.emails (Extra emails) | $0.90 per 1,000 emails | $0.90 per 1,000 emails | "Pro $35/mo 100,000 $0.90" and "overage rates apply only to emails sent beyond the included monthly volume" | [page](https://resend.com/docs/knowledge-base/what-is-resend-pricing) | 2026-12-24 | right |
| 83 | resend: pro-100k | sold_in.emails (Extra emails) | 1,000 | 1,000 | "Overages are billed in buckets of 1,000 emails at your plan's overage rate." | [page](https://resend.com/pricing) | 2026-12-24 | right |
| 84 | resend: pro-50k | limit.emails | 50,000 | 50,000 | "Pro $20/mo 50,000 $0.90" and "Transactional Email plans are based on the number of emails sent and received each month." | [page 1](https://resend.com/pricing), [page 2](https://resend.com/docs/knowledge-base/what-is-resend-pricing) | 2026-12-24 | right |
| 85 | resend: pro-50k | past.emails | pay_as_you_go | pay_as_you_go | "With pay-as-you-go pricing, you can continue sending beyond your monthly quota and only pay for what you use." and "Overages are off until a team admin turns on Transactional pay-as-you-go on the Usage page. While they are off, sending stops at your monthly quota until the next billing cycle." | [page 1](https://resend.com/pricing), [page 2](https://resend.com/docs/knowledge-base/account-quotas-and-limits) | 2026-12-24 | right |
| 86 | resend: pro-50k | price.base (Pro) | $20.00 a month | $20.00 a month | "Pro $20/mo 50,000 $0.90" | [page](https://resend.com/pricing) | 2026-12-24 | right |
| 87 | resend: pro-50k | price.daily (Emails in one day) | $0.00 (no daily limit) | $0.00 (no daily limit) | "Paid plans have no daily sending limit" | [page](https://resend.com/docs/knowledge-base/what-is-resend-pricing) | 2026-12-24 | right |
| 88 | resend: pro-50k | price.emails (Extra emails) | $0.90 per 1,000 emails | $0.90 per 1,000 emails | "Pro $20/mo 50,000 $0.90" and "overage rates apply only to emails sent beyond the included monthly volume" | [page](https://resend.com/docs/knowledge-base/what-is-resend-pricing) | 2026-12-24 | right |
| 89 | resend: pro-50k | sold_in.emails (Extra emails) | 1,000 | 1,000 | "Overages are billed in buckets of 1,000 emails at your plan's overage rate." | [page](https://resend.com/pricing) | 2026-12-24 | right |
| 90 | resend: scale-100k | limit.emails | 100,000 | 100,000 | "Scale $90/mo 100,000 $0.90" and "Transactional Email plans are based on the number of emails sent and received each month." | [page 1](https://resend.com/pricing), [page 2](https://resend.com/docs/knowledge-base/what-is-resend-pricing) | 2026-12-24 | right |
| 91 | resend: scale-100k | past.emails | pay_as_you_go | pay_as_you_go | "With pay-as-you-go pricing, you can continue sending beyond your monthly quota and only pay for what you use." and "Overages are off until a team admin turns on Transactional pay-as-you-go on the Usage page. While they are off, sending stops at your monthly quota until the next billing cycle." | [page 1](https://resend.com/pricing), [page 2](https://resend.com/docs/knowledge-base/account-quotas-and-limits) | 2026-12-24 | right |
| 92 | resend: scale-100k | price.base (Scale) | $90.00 a month | $90.00 a month | "Scale $90/mo 100,000 $0.90" | [page](https://resend.com/pricing) | 2026-12-24 | right |
| 93 | resend: scale-100k | price.daily (Emails in one day) | $0.00 (no daily limit) | $0.00 (no daily limit) | "Paid plans have no daily sending limit" | [page](https://resend.com/docs/knowledge-base/what-is-resend-pricing) | 2026-12-24 | right |
| 94 | resend: scale-100k | price.emails (Extra emails) | $0.90 per 1,000 emails | $0.90 per 1,000 emails | "Scale $90/mo 100,000 $0.90" and "overage rates apply only to emails sent beyond the included monthly volume" | [page](https://resend.com/docs/knowledge-base/what-is-resend-pricing) | 2026-12-24 | right |
| 95 | resend: scale-100k | sold_in.emails (Extra emails) | 1,000 | 1,000 | "Overages are billed in buckets of 1,000 emails at your plan's overage rate." | [page](https://resend.com/pricing) | 2026-12-24 | right |
