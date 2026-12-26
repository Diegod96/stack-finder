# How accurate is Stack Finder?

Stack Finder reads a project's code, works out what it needs, and recommends a tool and plan. It uses facts from vendors' own pages: prices, limits and features. We checked those facts against the vendors' pages.

**All checking was done by AI agents, not by people.** They can miss things too.

There are several counts, made at different times. We never add them up.

## The blind test

**This is the number to trust for a project we have never tried.** We chose seven projects we had never used, one for each kind of tool, and wrote them down before the first run. Each was run once, on 25 December 2026. Two checkers read every fact without seeing each other's work, and each difference was settled on the vendor's own page. In doubt, it counted against us. Nothing was fixed before this count.

| | First result |
|---|---|
| Facts checked | 1,419 |
| Facts that are right | **1,383 (97.5%)** |
| Wrong facts, all marked "verified" (target: 0) | **32** |
| Facts wrongly shown as "unknown" | 4 |
| Sound picks | **5 of 7** |
| Bills that are right | 42 of 42 |
| Needs: right, wrong, missed | 20, 1, 4 |
| Sentences: true, false, not proven | 54, 4, 5 |
| AI cost of all seven runs | $0.0172 |

- **The 32 wrong facts:** 14 have a wrong value, 3 have a wrong note, and 15 are true but our quote does not prove them. No price is wrong.
- **There are probably more.** One checker found 15 wrong facts, the other 19, and only 2 were the same.

| Project | We looked for | Pick, as a side project | Facts | Wrong | Wrongly unknown | Sound |
|---|---|---|---|---|---|---|
| [openship](https://github.com/openshiporg/openship/tree/04a4621ea0e04e7ceef72fa56ce795672831f64e) | a database | Neon Launch, $7.86 | 363 | 11 | 2 | **no** |
| [Vynchronize](https://github.com/kyle8998/Vynchronize/tree/5ba335ac26ea3fa33ad533b73d0050c35bf20c16) | app hosting | Fly.io Free 512 MB, $0 | 214 | 3 | 0 | yes |
| [databasement](https://github.com/David-Crty/databasement/tree/5b93c9cf67a622b4f0b59c8ca5bcc84f6d83abba) | a server | Vultr 0.5 GB, $3.50 | 180 | 3 | 0 | **no** |
| [petdex](https://github.com/crafter-station/petdex/tree/917ede68d558e80330a3bb09261c73e349941d47) | a login service | Clerk Hobby, $0 | 349 | 12 | 1 | yes |
| [velobase-harness](https://github.com/velobase/velobase-harness/tree/a8dd7f5bf031bac16e17d4ebdd434d77142d2d94) | a payment service | Stripe with Billing, $51 | 82 | 2 | 1 | yes |
| [open-scouts](https://github.com/firecrawl/open-scouts/tree/992224cd92ace72e68fd00f0512e5a87f2a6acce) | an email service | Amazon SES, $0.30 | 130 | 1 | 0 | yes |
| [nextcrm-app](https://github.com/pdovhomilja/nextcrm-app/tree/f51d3b9170c1f76919886d1a2ddf1c3f34ac3ec1) | an AI model | Ministral 3 (3B), $1.20 | 101 | 0 | 0 | yes |

**The two picks that were not sound:**

- **openship:** Aiven Developer at $5 probably fits and costs less. We left it out because we did not know one thing about it, and the report did not say so.
- **databasement:** its own files ask for 768 MB of memory. We gave it a server with 512 MB.

[Every mistake, with the vendor's words](accuracy/blind.md).

## The same seven projects, after the fixes

**This is not a blind test.** We fixed what the blind test found, ran the same projects again, and did that three times. These numbers show that the fixes worked. They do not show how a new project would do. **Only the first result was blind.**

We aimed for no wrong fact marked "verified", seven sound picks and no false sentence. We met the first two. **We missed the third by one sentence.**

| | Blind test | After round 1 | After round 2 | After round 3 |
|---|---|---|---|---|
| Facts | 1,419 | 1,470 | 1,474 | 1,494 |
| Right | 1,383 (97.5%) | 1,463 (99.5%) | 1,469 (99.7%) | **1,493 (99.9%)** |
| Wrong, all marked "verified" | 32 | 7 | 4 | **0 found** |
| Wrongly unknown | 4 | 0 | 1 | 1 |
| Sound picks | 5 of 7 | 7 of 7 | 7 of 7 | **7 of 7** |
| Bills that are right | 42 of 42 | 42 of 42 | 42 of 42 | 42 of 42 |
| Needs: right, wrong, missed | 20, 1, 4 | 23, 2, 0 | 25, 0, 0 | 25, 0, 0 |
| Sentences: false, not proven | 4, 5 | 4, 1 | 1, 2 | **1**, 0 |
| AI cost of all seven runs | $0.0172 | $0.0306 | $0.0059 | $0.0363 |

- **In each round, two new checkers** read every new or changed fact and every sentence. The other facts kept their earlier result. In the last round that was 41 facts, plus 10 others by each checker.
- **nextcrm-app had moved to newer code in all three rounds.** Round 1 read commit [`4cd7de28`](https://github.com/pdovhomilja/nextcrm-app/tree/4cd7de283909ea7cb1534a4735c52952fbc3c578), and rounds 2 and 3 read [`dbfdff6f`](https://github.com/pdovhomilja/nextcrm-app/tree/dbfdff6f01afaa8000a15e4dadac017b9918c62c). Between those two, no change in its code changed its needs. The needs we found since the blind test, tools and fixed JSON answers, were already in the code that the blind test read. Our fixes found them, not the newer code. The other six projects were read at the same commit every time.
- **One fix broke something.** For about 20 minutes, database runs on the live site stopped with no report, because #77 added a vendor page of 1.2 million characters. The last round found it, and #78 fixed it.
- **Two picks changed:** openship now gets Aiven Developer at $5. For databasement two 1 GB servers tie at $5, Linode Nanode and Vultr.

## What we fixed

| What | Pull requests |
|---|---|
| We read all of a project's code, within limits, so fewer needs are missed | #71, #73 |
| We start from the memory that a project's own files ask for | #69 |
| We say what happens past a limit only when the vendor does | #70, #72 |
| Each number, region and fee has its own quote | #72, #75, #77 |
| The report names a cheaper plan that was left out, and what we do not know about it | #68 |
| The words say no more than we know: no open need called "not needed", no guess told as the project's wish, no setup switch that no fact shows | #66, #68, #74, #76 |
| Facts that the pages do not state are not looked up again on every run, which had cost up to 9 cents | #65 |
| A failure while saving, or one very long page, no longer stops a run | #64, #78 |

## What is still wrong or missing

**Found in the last check**

- **One sentence is false.** In nextcrm-app's report the AI wrote "Nobody has yet answered whether Mistral keeps what you send private." Mistral does answer it: it may train on what you send until you turn that off. The summary and the tip in the same report say so.
- **One fact is wrongly unknown.** WorkOS includes passkeys in its $0 plan, but says to set up its $99 a month domain before real use. We show "unknown" with that note.
- **Some warnings are not beside the sentence that needs them.** petdex's report says that if you need passkeys, the pick becomes Supabase Auth Free. It does not say there that Supabase calls its passkeys experimental. Vynchronize's tip keeps the app always on, but only the summary says to ask for one machine. With two, the plan is no longer free.

**In what we write**

- **AI words its sentences anew each time,** so a new doubtful one can appear. Code refuses the kinds we have seen. It does not catch every made-up setup step, such as "add" or "connect".
- **A report can have no written explanation.** Our checks can refuse every answer the AI gives. That happened to Worklenz in its last run. Its pick, bill and summary are still right. The run's log then says "the AI could not be used", which is misleading. We do not save what was refused, so we cannot tell yet whether a check is too strict.
- **Three things about Aiven are worked out by us, not stated by Aiven:** that it keeps locks for a whole session, that LISTEN/NOTIFY works, and that its Startup plan is always on. The notes say so.
- **Some stories are old or about another tool.** In the last seven reports, 21 of 106 were older than five years and about 10 were about something else. The old ones were saved before we fixed the search, and saved stories are replaced after a day. We have not yet seen a report with the new search. Stories never affect a pick.

**In what we can show**

- **Memory is a minimum.** databasement asks for 0.75 GB, so a 1 GB server leaves about 0.25 GB for the system, and the report does not say so. We also do not count databases or caches that a project brings with it.
- **Two needs we cannot show.** Vaultwarden needs HTTPS, and excalidraw-room must run as a single copy.
- **We guess the amounts.** Code does not show how many users, payments or emails a project has, so we use three sizes. We count $20 for a payment, but keeper.sh charges $9 and cobudget €20. We also guess about ten people in a team.
- **Payment prices are for a US business and US cards.** cobudget sells in euros, so its real fees differ. The notes say what a foreign card costs.
- **Clerk's own payments fee is not counted.** Clerk takes 0.7% if you also sell subscriptions through it. next-shadcn-dashboard-starter does.
- **Two picks are for a small Vultr server at $3.50 a month.** It fits uptime-kuma and Vaultwarden on paper and costs the least. But Vultr means it for early development and testing, and sells it in New Jersey only. The report says so beside the pick.
- **Very big projects are still read in part.** We read up to 6 MB of code, and only some files of a project over 100 MB. The report says how many files were not read.

**In the cost of a run**

- **A run can stop before it has spent its $0.50 limit.** Before each AI call it sets aside the most that call could cost, for several tools at once. A run with many long vendor pages could reach the limit that way.
- **A very long vendor page is left out.** What only that page says stays unknown, and the report names the page.
- **An answer can be a week old.** When a vendor's pages do not state a fact, we ask again only after 7 days, or when a page changes.

**In the price lists**

- **Our reader is blocked on three pages:** Akamai's [price page](https://www.akamai.com/cloud/pricing/cpu) (that Linode's extra transfer is charged per GB), Vultr's [API reference](https://www.vultr.com/api/) and Vultr's [FAQ](https://www.vultr.com/resources/faq/). We keep the facts we read there ourselves, but the daily check cannot see a change on those pages.
- **Heroku does not say what happens past 2 TB of transfer a month,** so we show it as unknown.

## Older counts, not blind

We used these 14 projects to find bugs, so the "after" numbers show only that the fixes worked. No second checker went over the last counts.

**Logins, payments, email and AI models.** Eight projects, checked on 24 and 25 December 2026, with one round of fixes between.

| | Before the fixes | After the fixes |
|---|---|---|
| Facts checked | 400 | 662 |
| Facts that are right | 382 (95.5%) | 662 (100%) |
| Wrong facts marked "verified" | 16 | 0 found |
| Sound picks | 5 of 8 | 8 of 8 |
| Middle AI cost of a run | $0.0010 | $0.0007 |

Three of these reports had a false or unproven sentence. We ran keeper.sh, cobudget and Worklenz again on 26 December (UTC), and the picks and bills are the same. Every sentence in the new keeper.sh and cobudget explanations is true, though one word in cobudget's is misspelled. Worklenz got no written explanation, so there we cannot show that the fix works.

**Databases, app hosting and servers.** Six projects, checked on 24 December 2026, with three rounds of fixes between.

| | Before the fixes | After the fixes |
|---|---|---|
| Facts checked | 564 | 725 |
| Facts that are right | 485 (86.0%) | 723 (99.7%) |
| Wrong facts marked "verified" | 40 | 0 found |
| Sound picks | 1 of 6 | 6 of 6 |
| Average AI cost of a run | $0.0051 | $0.0053 |

## How we measured

- **A fact is right** when the vendor's live page states it and our quote proves it. A true fact with a quote that does not prove it, or with a false note, counts as wrong.
- **An unknown is right** only when we found no vendor page that states the answer.
- **Units:** memory in GiB counts as GB. Disk or data transfer in GiB shown as GB is wrong, because 1 GiB is 1.07 GB.
- **A pick is sound** when it meets the project's needs, its bill is right when worked out separately, and we left out no cheaper plan that fits.
- **AI cost** is what each run spent. Runs reuse facts already on file, so reading a vendor for the first time costs more.
- **One fact can cover several plans.** The fixes also added plans and facts, so the totals before and after differ.

The 14 older projects, at the commit we read:

| Project | We looked for | Commit |
|---|---|---|
| [knowledgefutures/pubplatform](https://github.com/knowledgefutures/pubplatform/tree/b267d454285bedcdffa6441ae5b40a2c7cfd95a4) | a database | `b267d454` |
| [miniflux/v2](https://github.com/miniflux/v2/tree/09473722554f9996a22b9abbcea1ad75f68c2e52) | a database | `09473722` |
| [umami-software/umami](https://github.com/umami-software/umami/tree/71b7be542490e6b7b342e4cf6873af592fbc1833) | app hosting | `71b7be54` |
| [excalidraw/excalidraw-room](https://github.com/excalidraw/excalidraw-room/tree/03ff435860b508d7cd9e005cfc90f7977ae2a593) | app hosting | `03ff4358` |
| [louislam/uptime-kuma](https://github.com/louislam/uptime-kuma/tree/90ad84f78c9f4ae9a00b0dc38cc90496694e6b73) | a server | `90ad84f7` |
| [dani-garcia/vaultwarden](https://github.com/dani-garcia/vaultwarden/tree/7a10c27a9591567906f90071b7bf0f6370a3a64f) | a server | `7a10c27a` |
| [Kiranism/next-shadcn-dashboard-starter](https://github.com/Kiranism/next-shadcn-dashboard-starter/tree/52ff8c144d8c169be7f9f1d242bd0caec0d05b2f) | a login service | `52ff8c14` |
| [adityaphasu/notion-clone](https://github.com/adityaphasu/notion-clone/tree/5b6fbd4013d8898fca674aa01ed668828d90f71a) | a login service | `5b6fbd40` |
| [ridafkih/keeper.sh](https://github.com/ridafkih/keeper.sh/tree/ffeb3b825e0e6a97d4664a984bc6e840d5cc593e) | a payment service | `ffeb3b82` |
| [cobudget/cobudget](https://github.com/cobudget/cobudget/tree/fc667f08ca21df02d332fc719d5aac40441c99bc) | a payment service | `fc667f08` |
| [gokulkrishh/expense.fyi](https://github.com/gokulkrishh/expense.fyi/tree/d0396e976b95a85d064ae166105c1582fbe93e56) | an email service | `d0396e97` |
| [Worklenz/worklenz](https://github.com/Worklenz/worklenz/tree/465ab6ca3ca523a0eda139b1f5cd78ad0f16326c) | an email service | `465ab6ca` |
| [sqlchat/sqlchat](https://github.com/sqlchat/sqlchat/tree/b8e64f79fd4290d743c74aafbf3c1bf5ad7e2403) | an AI model | `b8e64f79` |
| [abi/screenshot-to-code](https://github.com/abi/screenshot-to-code/tree/f2e5bbdd1dd5d93c259548d9bccf54e2a5f06a30) | an AI model | `f2e5bbdd` |

The detail. Each file describes the day it was written, so some problems it calls open are fixed now.

- **The blind test:** [project by project](accuracy/blind.md).
- **The older counts, after the fixes:** [logins, payments, email and AI models](accuracy/after-new-kinds.md), and [databases, app hosting and servers](accuracy/after.md).
- **The older counts, before the fixes,** with every fact we checked: [logins](accuracy/logins.md), [payments](accuracy/payments.md), [email](accuracy/email.md), [AI models](accuracy/ai-models.md), [databases](accuracy/databases.md), [app hosting](accuracy/hosting.md) and [servers](accuracy/servers.md).
