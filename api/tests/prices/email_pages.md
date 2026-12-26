<!-- page: https://resend.com/pricing -->
## Transactional Email

| Plan       | Price     | Emails/mo | Overage (per 1,000) |
| ---------- | --------- | --------- | ------------------- |
| Free       | $0/mo     | 3,000     | —                   |
| Pro        | $20/mo    | 50,000    | $0.90               |
| Pro        | $35/mo    | 100,000   | $0.90               |
| Scale      | $90/mo    | 100,000   | $0.90               |

### Marketing plans

All plans include: RESTful API, SMTP relay, official SDKs, inbound emails, batch sending, open & link tracking, React Email, multi-region, DKIM/SPF/DMARC, webhooks, SOC 2 Type II, GDPR compliance, MFA, and API key permissions.

### What happens if I send more emails than my plan allows?

With pay-as-you-go pricing, you can continue sending beyond your monthly quota and only pay for what you use. Overages are billed in buckets of 1,000 emails at your plan's overage rate. You can enable this in your team settings under "Transactional Overages." If you don't enable pay-as-you-go and exceed your plan limits, you will be notified and given the option to upgrade to a higher plan.

### How are inbound emails counted?

Each received email counts towards your transactional emails quota.

### Can I send my newsletter through the /emails API instead of Broadcasts?

Yes. A newsletter can be sent through the /emails API, or through the /broadcasts API or the Broadcasts interface in the dashboard. Either way your recipients must have consented to receive it and must be able to unsubscribe: Broadcasts handle the unsubscribe link for you when your message includes the {{{RESEND_UNSUBSCRIBE_URL}}} placeholder, while emails sent through the /emails API need your own visible unsubscribe link plus the List-Unsubscribe and List-Unsubscribe-Post headers. Every recipient of an /emails API send counts as one email against your transactional quota; broadcasts count against your contacts instead.

# Resend Pricing

## Marketing Email

| Plan          | Price   | Contacts/mo |
| ------------- | ------- | ----------- |
| Pro marketing | $40/mo  | 5,000       |

<!-- page: https://resend.com/docs/knowledge-base/account-quotas-and-limits -->
# What are Resend account quotas and limits?

When a quota stops a send, the API returns a `429` error with `daily_quota_exceeded` or `monthly_quota_exceeded`. Resend doesn't queue or retry that email. You can send it again after the quota resets or after you upgrade your plan.

## Free Account Quotas and Limits

* Transactional emails: daily email quota of 100 emails/day and 3,000 emails/month. This quota includes both sent and received emails. Multiple `To`, `CC`, or `BCC` recipients in sent emails count as separate emails towards this quota. The daily quota is a UTC calendar day (00:00–24:00 UTC) and resets at midnight UTC. It is not a rolling 24-hour window from your first send or from when you hit the limit.

## Overage Limits

Paid plans can turn on pay-as-you-go overages, which let you keep sending emails after you reach your monthly quota. Overages are off until a team admin turns on **Transactional pay-as-you-go** on the [Usage page](https://resend.com/settings/usage). While they are off, sending stops at your monthly quota until the next billing cycle.

# What are Resend account quotas and limits?

## Free Account Quotas and Limits

* Marketing emails: unlimited emails to up to 1,000 contacts per month.

# What are Resend account quotas and limits?

## Overage Limits

> Overage sending is capped by an overage limit, set as a percentage of your monthly quota. The default is 400%, so you can send up to 5x your monthly quota in a billing cycle. Once you reach the limit, sending is paused until the next billing cycle.

<!-- page: https://resend.com/docs/webhooks/emails/bounced -->
# email.bounced

> Received when an email bounces.

Event triggered whenever the recipient's mail server **permanently rejected the email**.

<!-- page: https://resend.com/docs/knowledge-base/what-is-resend-pricing -->
## Transactional Email

Transactional Email plans are based on the number of emails sent and received each month. Multiple `To`, `CC`, or `BCC` recipients count as separate emails.

| Plan | Price | Emails/mo | Overage per 1,000 emails |
| - | - | - | - |
| Pro | \$20/mo | 50,000 | \$0.90 |
| Pro | \$35/mo | 100,000 | \$0.90 |
| Scale | \$90/mo | 100,000 | \$0.90 |

The Free plan is limited to 100 emails per day. Paid plans have no daily sending limit, and overage rates apply only to emails sent beyond the included monthly volume.

<!-- page: https://postmarkapp.com/pricing -->
### Free

$0.00/mo

Test your integration with 100 emails/month

100 emails/month.

No overages allowed in this plan.

### Basic

$15.00/mo

For solo developers and smaller teams

Starting at 10,000 emails/month.

Extra emails @ $1.80 / 1,000

### Pro

$16.50/mo

For start-ups and small businesses

Starting at 10,000 emails/month.

Extra emails @ $1.30 / 1,000

### Do you offer a free trial?

All new accounts start off on our free developer plan with 100 emails per month. Use it for however long you need, it doesn’t expire.

### Can I send bulk marketing email through Postmark?

Yes you can! To comply with industry best practices and to maintain our high deliverability, it's important though that transactional and marketing emails never mix. That's why we created [Message Streams](https://postmarkapp.com/message-streams), a parallel but completely separate sending infrastructures for your transactional and broadcast emails.

## How many emails do you send and receive each month?

### Platform

Extra emails @ $1.20 / 1,000

<!-- page: https://postmarkapp.com/support/article/1107-how-does-monthly-pricing-work -->
### Custom activity retention: **Starts at $5**/month

- We offer a Free Developer plan that is limited to 100 emails a month with no monthly overages allowed.

## What happens if I need more emails than my plan allows?

There's no limit on the number of emails you can send on a monthly subscription. Your service will continue working if you send/receive more than your limit, and you'll be charged overages for the additional emails you use in your next month's bill. For example, on the 10,000 emails/month plan, you will pay $15 every month, even if you use 0 emails. If you use more than 10,000 emails, you'll pay more than $15. For example, if you were to select the 10,000 emails/month plan, and you need to send/receive 25,000 emails, you'll pay an overage for the 15,000 difference. This happens automatically—there's no action needed on your part.

<!-- page: https://postmarkapp.com/developer/user-guide/send-email-with-smtp -->
#### Why use SMTP instead of the API?

Quite often you have your web application delivering emails using SMTP and a migration to Postmark would require you to change your code. With SMTP access at your disposal, you can simply change a configuration setting in your application and instantly switch delivery to Postmark.

<!-- page: https://postmarkapp.com/developer/webhooks/bounce-webhook -->
### What is a bounce webhook?

A bounce webhook will push a JSON event to your application right after Postmark processes the bounce report. The events are triggered when inbox providers respond to email sending through Postmark with outcomes such as a hard bounce, soft bounce, undeliverable, etc.

<!-- page: https://postmarkapp.com/blog/announcing-the-postmark-challenge-inbox-innovators -->
## Getting started & how to participate

Getting started is straightforward. You'll need a Postmark account to use the Inbound Email Processing feature. The good news? Our free trial includes up to 100 inbound emails per month, which should be plenty for building and testing your challenge submission. If you find yourself needing more capacity, [contact us](https://postmarkapp.com/contact/) and we’ll give you a credit for the [Pro tier plan](https://postmarkapp.com/pricing/), which includes inbound processing with higher limits.

<!-- page: https://postmarkapp.com/blog/new-we-made-pro-and-platform-tier-features-accessible-to-lower-volume-email-plans -->
## **What's changed?**

- Need inbound processing? Jump to 50k plan at $60.50/month

- Pro features at 10K volume: was $60.50/month, **now $16.50/month**

The Basic tier remains unchanged at $15/month for 10,000 emails.

<!-- page: https://postmarkapp.com/updates/pro-and-platform-tier-features-now-accessible-to-lower-volume-plans -->
## Choose the plan that fits your needs

**10K Pro ($16.50/month)** - For startups and small businesses

- 10,000 emails included

- Up to 6 users

- Up to 10 servers and 30 streams

- Inbound email processing

**10K Platform ($18/month)** - For agencies and larger teams

- 10,000 emails included

- Unlimited users, servers, and streams

- Inbound email processing

<!-- page: https://aws.amazon.com/ses/pricing/ -->
### Amazon SES Pricing Plans

| | | | |
| --- | --- | --- | --- |
|  | **Essentials** | **Pro** | **Enterprise** |
| 0 – 10M emails1 / month | $0.16 per 1,000 emails2 | $0.22 per 1,000 emails | $0.23 per 1,000 emails |
| 10 – 100M emails / month | $0.14 per 1,000 emails | $0.17 per 1,000 emails | $0.18 per 1,000 emails |
| \> 100M emails / month | $0.11 per 1,000 emails | $0.12 per 1,000 emails | $0.13 per 1,000 emails |

\3. New SES accounts and account x region combinations with no metered SES activity since June 1, 2025 will start on the Essentials plan beginning July 21, 2026. You can upgrade or switch to à-la-carte pricing at any time.

### Compare plans

Send transactional and marketing email at scale using the SES API, SMTP interface, or an AWS SDK.

### À la carte pricing

- With Amazon SES à la carte pricing, you pay only for what you use with no minimum fees or mandatory service usage. You are billed separately for sending and receiving emails, data usage, and additional features.

| Service / Feature | Price | Additional charges |
| --- | --- | --- |
| Outbound email | $0.10 / 1,000 emails | $0.12 per GB of attachment data sent 1 |

<!-- page: https://docs.aws.amazon.com/ses/latest/dg/pricing-plans.html -->
# Pricing plans

## Choose and manage your plan

You select and manage your pricing plan on the Amazon SES console **Pricing plan** page. Plans apply for each account and each AWS Region, so you manage your plan separately in each Region where you use Amazon SES.

### Changing or canceling your plan

+ **Cancel your plan** – Choose **Cancel plan** to return to à la carte pricing.

<!-- page: https://docs.aws.amazon.com/ses/latest/dg/smtp-credentials.html -->
# Obtaining Amazon SES SMTP credentials using IAM

You need Amazon SES SMTP credentials to access the SES SMTP interface.

<!-- page: https://docs.aws.amazon.com/ses/latest/dg/monitor-sending-activity-using-notifications.html -->
# Setting up event notifications for Amazon SES

In order to send email using Amazon SES, you must have a system in place for managing bounces and complaints. Amazon SES can notify you of bounce or complaint events in three ways: by sending a notification email, by notifying an Amazon SNS topic, or by publishing sending events. This section contains information about setting up Amazon SES to send certain kinds of notifications by email or by notifying an Amazon SNS topic. For more information about publishing sending events, see [Monitor email sending using Amazon SES event publishing](monitor-using-event-publishing.md).

<!-- page: https://docs.aws.amazon.com/ses/latest/dg/receiving-email.html -->
# Email receiving with Amazon SES

Besides using Amazon SES to manage your email sending, you can also configure SES to receive email on behalf of one or more of your domains. As the email receiver, SES handles underlying mail-receiving operations, such as communicating with other mail servers, scanning for spam and viruses, blocking mail from untrusted sources (addresses on the block lists of either [Spamhaus](https://www.spamhaus.org/) or SES), and accepting mail for recipients in your domain.

<!-- page: https://aws.amazon.com/ses/ -->
## Why Amazon SES?

Amazon Simple Email Service (Amazon SES) is a cloud-based email service provider that can integrate into any application for high-volume email automation. Whether you use an email software to send transactional emails, marketing emails, or newsletter emails, you pay only for what you use. Amazon SES is an email tool that also supports a variety of deployments including dedicated, shared, or owned IP addresses. Reports on sender statistics and email deliverability tools help businesses make every email count.

<!-- page: https://www.mailgun.com/pricing/ -->
## Need more? Get in touch with our team to tailor an Enterprise experience to fit your needs.

Free

Test us out for

$0/mo

3,000 emails/mo included

[Try for free](https://signup.mailgun.com/new/signup?plan_name=dev_free&currency=USD)

- Features include:

- 100 emails per day

- Ticket support

- RESTful email APIs and SMTP relay

- 1 custom sending domain

- Tracking, analytics, and webhooks

- 1 API key

- Email analytics and reporting

- 1 day log retention

- 1 inbound route

Basic

Starting at

$15/mo

10,000 emails/mo included

[Get started](https://signup.mailgun.com/new/signup?plan_name=basic_10k&currency=USD)

- Features include:

- No daily email limit

- Monthly email overage options

- RESTful email APIs and SMTP relay

- 1 custom sending domain

- Tracking, analytics, and webhooks

- 1 API key

- Email analytics and reporting

- Customizable dashboardNew

- 1 day log retention

- 5 inbound routes

Foundation

Free for 1 month, then

$35/mo

50,000 emails/mo included

[Start free trial](https://signup.mailgun.com/new/signup?plan_name=foundation_50k_trial&currency=USD)

- Everything on Basic plus...

- Full access to our RESTful email APIs and SMTP relays

- 1,000 custom sending domains

- Email template builder and API

- Tracking, analytics, and webhooks

- 5 days log retention

- 1 day message retention

- Full access to inbound routing

Extra emails & validations

from $1.30 / 1,000 emails

<!-- page: https://help.mailgun.com/hc/en-us/articles/43583501539355-Mailgun-Integration-Guide-Replit-AI-Powered-Email-Setup -->
# **FAQ**

**What if I exceed the free tier limit?**

Mailgun stops sending until the next day or you upgrade to a paid plan. For production apps, plan for paid tier usage.

<!-- page: https://help.mailgun.com/hc/en-us/articles/203068914-What-does-the-Free-plan-offer -->
# **Overview**

Mailgun's **Free plan** requires no credit card and offers the following:

- 100 messages per day

<!-- page: https://www.mailgun.com/solutions/email-newsletter-service/ -->
## Explore beyond email newsletters

Mailgun has a variety of features for companies in need of sending email newsletters.

<!-- page: https://documentation.mailgun.com/docs/mailgun/user-manual/webhooks/webhooks -->
# Webhooks

| **Event** | **Description** |
| --- | --- |
| permanent_fail | Mailgun could not deliver the email to the recipient email server due to a permanent failure (recipient address does not exist, etc) and will NOT re-attempt delivery. |

<!-- page: https://help.mailgun.com/hc/en-us/articles/6745531451547-What-happens-if-I-send-more-emails-than-my-monthly-plan-provides -->
# **Overview**

The pricing in the table below describes the costs for any excess messages (or overages, to use a different term) sent during a given month. Each US Dollar ($) amount is the cost **per 1,000 emails** sent based on your ***sending volume tier,*** i.e. how many messages your account has sent so far during the month.

| **Per 1,000 messages** | **Plan: Basic** | **Plan: Foundation** | **Plan: Scale** |
| --- | --- | --- | --- |
| 10,000 | $1.80 | N/A | N/A |
| 50,000 | $1.80 | $1.30 | N/A |
| 100,000 | $1.80 | $1.10 | $1.10 |

Additional email charges will be automatically billed when your plan renews. If, however, you upgrade your plan to cover the excess emails before the end of the billing cycle, those additional emails sent will not be billed, but will be deducted from your newly updated subscription's email allocation.

Extra usage cannot be deactivated. We strongly advise you to keep an eye on your volume of sent emails to avoid any unwanted extra charges. You can monitor your usage from your account dashboard.

<!-- page: https://developers.cloudflare.com/workers/platform/pricing/ -->
# Pricing

The Workers Paid plan includes Workers, Pages Functions, Workers KV, Hyperdrive, and Durable Objects usage for a minimum charge of $5 USD per month for an account. The plan includes increased initial usage allotments, with clear charges for usage that exceeds the base plan. There are no additional charges for data transfer (egress) or throughput (bandwidth).

<!-- page: https://developers.cloudflare.com/email-service/platform/pricing/ -->
## Plan pricing

Email Sending and Email Routing are available on both the Workers Free and Workers Paid plans. On the Workers Free plan, Email Sending sends only to [verified destination addresses](https://developers.cloudflare.com/email-service/configuration/destination-addresses/) in your account. Sending to any other recipient requires the Workers Paid plan.

|  | Outbound emails (Email Sending) | Inbound emails (Email Routing) |
| --- | --- | --- |
| **Workers Paid** | 3,000 included per month, then $0.35 per 1,000 emails | Unlimited |

<!-- page: https://developers.cloudflare.com/email-service/api/send-emails/smtp/ -->
# SMTP

Cloudflare Email Service exposes an authenticated SMTP submission endpoint so you can send emails from any application, framework, or off-the-shelf mail client that speaks SMTP. Use SMTP when the [REST API](https://developers.cloudflare.com/email-service/api/send-emails/rest-api/) and the [Workers binding](https://developers.cloudflare.com/email-service/api/send-emails/workers-api/) are not a good fit — for example, when integrating an existing application that already speaks SMTP, or a language-native SMTP library (Nodemailer, `smtplib`, PHPMailer, JavaMail).

# SMTP

## Endpoint

Cloudflare only offers SMTP submission on port `465` with implicit TLS. Plaintext SMTP, opportunistic `STARTTLS` on port `587`, and unauthenticated relay on port `25` are not supported for outbound submission. Port `25` is reserved for inbound mail to [Email Routing](https://developers.cloudflare.com/email-service/api/route-emails/).

<!-- page: https://developers.cloudflare.com/email-service/examples/email-sending/sync-recipient-records/ -->
## Review the event flow

1. Email Sending publishes bounce and complaint events.

<!-- page: https://developers.cloudflare.com/email-service/reference/event-subscriptions/ -->
# Event subscriptions

[Event subscriptions](https://developers.cloudflare.com/queues/event-subscriptions/) allow you to receive messages when events occur across your Cloudflare account. Cloudflare products (e.g., [KV](https://developers.cloudflare.com/kv/), [Workers AI](https://developers.cloudflare.com/workers-ai/), [Workers](https://developers.cloudflare.com/workers/)) can publish structured events to a [queue](https://developers.cloudflare.com/queues/), which you can then consume with Workers or [HTTP pull consumers](https://developers.cloudflare.com/queues/configuration/pull-consumers/) to build custom workflows, integrations, or logic.

<!-- page: https://developers.cloudflare.com/email-service/ -->
# Cloudflare Email Service

- **Email Sending** Beta sends outbound transactional emails.

- **Email Routing** processes incoming emails with Workers or forwards them to destination addresses.

<!-- page: https://developers.cloudflare.com/email-service/reference/faq/ -->
## Can I use Email Service for marketing emails?

No. Email Service supports transactional email only.

<!-- page: https://postmarkapp.com/pricing.txt -->
## Plans

Postmark offers four plans. Pricing scales with your monthly email volume (emails sent and received). Use the volume slider on the pricing page to see the exact price at your tier.

## Pricing by Volume

| Monthly volume | Basic     | Pro (Most Popular) | Platform  |
| -------------- | --------- | ------------------ | --------- |
| 10,000         | $15.00    | $16.50             | $18.00    |
| 50,000         | $55.00    | $60.50             | $66.00    |
| 125,000        | $115.00   | $126.50            | $138.00   |

## Overage Rates by Volume

Extra emails beyond your plan's included volume are billed per 1,000:

| Monthly volume | Basic   | Pro     | Platform |
| -------------- | ------- | ------- | -------- |
| 10K–125,000    | $1.80   | $1.30   | $1.20    |

<!-- page: https://postmarkapp.com/support/article/1285-pricing-billing-faq -->
## What happens if I consume all the emails in my plan?

Your sending will not be paused. We will charge you for [Additional emails outside of your plan](https://postmarkapp.com/support/article/1107-how-does-monthly-pricing-work). Currently, it is not possible to disable the sending of Additional emails or set up any limits to your sending. To track your consumption, we recommend setting up [Delivery](https://postmarkapp.com/developer/webhooks/delivery-webhook) and [Bounce webhooks](https://postmarkapp.com/developer/webhooks/bounce-webhook#) and tracking those numbers as indicators of consumed emails.

<!-- page: https://postmarkapp.com/support/article/1084-how-does-the-account-approval-process-work -->
# How does the account approval process work?

When you first sign up for Postmark you can send to email addresses on any domains you own. Until your account is approved, you won’t be able to send to any email address outside the domains you’ve added to your account and verified. We manually review each new account to ensure it won’t be used to send emails that can potentially hurt our sending reputation and affect our customers’ deliverability and time to inbox. This approval process is one way we help maintain the best time to inbox and deliverability in the industry.

## How long does the review process take?

The review process will be completed in less than 24 hours on weekdays and a little longer on the weekends. We will reach out and notify you whether you are approved or not. Check out our help article for more information on [the types of messages that are a good fit for Postmark](https://postmarkapp.com/support/article/1082-what-types-of-messages-are-a-good-fit-for-postmark).

<!-- page: https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html -->
## Request production access (Moving out of the Amazon SES sandbox)

We place all new accounts in the Amazon SES *sandbox*. The sandbox status for your account is unique per each AWS Region. While your account is in the sandbox, you can use all of the features of Amazon SES. However, when your account is in the sandbox, we apply the following restrictions to your account:

+ You can only send mail **to** verified email addresses and domains, or to [the Amazon SES mailbox simulator](send-an-email-from-console.md#send-email-simulator).
+ You can send a maximum of 200 messages per 24-hour period.

1. In the navigation panel, choose **Account dashboard**.
1. In the warning box at the top of the console that says, "Your Amazon SES account is in the sandbox", on the right-hand side, choose **View Get set up page** followed by **Request production access**.

Once you submit a review of your account details, you can’t edit your details until the review is complete. The AWS Support team provides an initial response to your request within 96 hours.

<!-- page: https://signup.mailgun.com/new/signup?plan_name=foundation_100k&currency=USD -->
#### Monthly Recurring Cost:

Foundation 100k

$75.00

Plan Total:

$75.00/month

<!-- page: https://developers.cloudflare.com/email-service/platform/limits/ -->
## Daily sending limits

New accounts start with a conservative daily quota and scale up over time based on your sending behavior, deliverability rates, and account standing. Limits are applied per account and may be adjusted automatically as your reputation improves.

<!-- page: https://docs.aws.amazon.com/ses/latest/dg/sending-email-list-management.html -->
## List management overview

+ Only one contact list is allowed per AWS account.
+ A list can have a maximum of 20 topics.

### Creating a contact list

SES adds unsubscribe links to email that you send with a topic whose `SubscriptionManagement` is `ENABLED`. For more information, see [Using subscription management](sending-email-subscription-management.md).
