# How accurate is Stack Finder?

Stack Finder reads a project's code, works out what it needs, and recommends a tool and plan. It uses facts from vendors' own pages: prices, limits and features. We checked those facts by hand, fixed what was wrong, and checked again.

There are two counts, made at different times on different projects. We do not add them up.

**Logins, payments, email and AI models.** Eight open source projects. Checked on 24 December 2026, fixed, and checked again on 25 December.

| | Before the fixes | After the fixes |
|---|---|---|
| Facts checked | 400 | 662 |
| Facts that are right | 382 (95.5%) | 662 (100%) |
| Wrong facts marked "verified" (target: 0) | 16 | **0 found** |
| Facts shown as "unknown" | 8 (2.0%) | 7 (1.1%) |
| Of those, the vendor's pages really do not say | 6 | 7 |
| Sound picks | 5 of 8 | 8 of 8 |
| Middle AI cost of a run | $0.0010 (8 runs) | $0.0007 (8 runs) |
| Lowest and highest AI cost of a run | $0.0002 to $0.0119 | $0.0003 to $0.0938 |

One run cost $0.0938, far more than the rest, so the average went up from $0.0029 to $0.0122. The reason is below.

**Databases, app hosting and servers.** Six other open source projects. Checked on 24 December 2026, after three rounds of fixes. We have not counted these again since.

| | Before the fixes | After the fixes |
|---|---|---|
| Facts checked | 564 | 725 |
| Facts that are right | 485 (86.0%) | 723 (99.7%) |
| Wrong facts marked "verified" (target: 0) | 40 | **0 found** |
| Facts shown as "unknown" | 51 (9.0%) | 16 (2.2%) |
| Of those, the vendor's pages really do not say | 12 | 14 |
| Sound picks | 1 of 6 | 6 of 6 |
| Average AI cost of a run | $0.0051 (6 runs) | $0.0053 (6 runs) |

**We found no wrong fact in either last check, but there may still be some.** No second reviewer went over the last counts. Earlier, in databases, hosting and servers, a second reviewer found eight wrong facts that we had missed.

**This is not a blind test.** We used these same projects to find the bugs, so the "after" numbers show that the fixes worked. A project we have never tried may do worse.

## What is still wrong or missing

**In what we write**

- **Three reports had a false or unproven sentence.** Code picks the tool, but AI writes a short explanation and a setup tip. For keeper.sh and cobudget, the tip was wrong about a Stripe fee. For Worklenz, the explanation said something its code does not show. We fixed the notes and instructions behind them the same night. We have not run those three projects again since, so we do not know that the sentences are right now. [The details](accuracy/after-new-kinds.md#explanations-and-setup-tips).
- **An explanation can still say too much.** For notion-clone it says passkeys and two other features "are not yet needed". Nobody has answered that question.
- **Old stories.** Some reports still showed stories from 2012 to 2021, or about another tool. They were saved before we fixed the search. Saved stories are replaced after a day. Stories never affect a pick.

**In what we can show**

- **Two needs we cannot show.** Vaultwarden needs HTTPS, and excalidraw-room must run as a single copy.
- **We guess the amounts.** Code does not show how many users, payments or emails a project has, so we use three sizes. We count $20 for a payment, but keeper.sh charges $9 and cobudget €20. We also guess about ten people in a team.
- **Payment prices are for a US business and US cards.** cobudget sells in euros, so its real fees differ. The notes say what a foreign card costs.
- **Clerk's own payments fee is not counted.** Clerk takes 0.7% if you also sell subscriptions through it. next-shadcn-dashboard-starter does.
- **Two picks are for a small Vultr server at $3.50 a month.** It fits uptime-kuma and Vaultwarden on paper and costs the least. But Vultr means it for early development and testing, and sells it in New Jersey only. The page now says the first part beside the pick. The next server costs $4.
- **We do not read every file.** For screenshot-to-code, 54 of 204 files were over our limit. We found no missed need there.

**In the cost of a run**

- **Some runs cost about 9 cents.** When a project needs something that a vendor's pages never state, we read those pages again on every run. next-shadcn-dashboard-starter needs teams, and Supabase Auth's pages do not state two facts about them. This is not fixed.

**In the price lists**

- **Heroku does not say what happens past 2 TB of transfer a month,** so we show it as unknown.
- **Our own list was not always what the site showed.** A change to a price list now always reaches the live site, even if its date was not updated. Before this, 19 plans on the live site were out of date, and one pick was wrong: Clerk at $100 a month instead of a $0 plan. The two login projects were run again after that fix, and the numbers here are from those runs.
- **We cannot reread one Vultr page.** Its [FAQ](https://www.vultr.com/resources/faq/) blocks our page reader. It is our only proof that the $3.50 server is meant for testing.

## How we measured

- **A fact is right** when the vendor's live page states it and our quote proves it. A true fact with a quote that does not prove it counts as wrong.
- **An unknown is right** only when we found no vendor page that states the answer.
- **Units:** memory in GiB counts as GB. Disk or data transfer in GiB shown as GB is wrong, because 1 GiB is 1.07 GB.
- **A pick is sound** when it meets the project's needs, its bill is right when worked out by hand, and we left out no cheaper plan that fits.
- **AI cost** is what each run spent. Runs reuse facts already on file, so reading a vendor for the first time costs more.
- **One fact can cover several plans.** The fixes also added plans and facts, so the totals before and after differ.

**Logins, payments, email and AI models.** One round of fixes. In the last count we checked all 338 new or changed facts in full. The other 324 kept their earlier result, and we checked that each quote is still on its page. Logins grew most, mainly because we list each size of Auth0's plans as its own plan. The same kind of fact is then counted once for each size.

**Databases, app hosting and servers.** Three rounds. The first fixed what the first check found. We counted again, and 9 wrong facts were left. The second round fixed those, and a third check found 4 more. The third round fixed those. In the last count we checked all 174 new or changed facts in full. The other 551 kept their earlier result. For those we checked that each quote is still on its page, and looked for other pages from the same vendor that correct it.

The projects, at the commit we read:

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

The detail:

- **After the fixes:** [logins, payments, email and AI models](accuracy/after-new-kinds.md), and [databases, app hosting and servers](accuracy/after.md).
- **Before the fixes,** with every fact we checked: [logins](accuracy/logins.md), [payments](accuracy/payments.md), [email](accuracy/email.md), [AI models](accuracy/ai-models.md), [databases](accuracy/databases.md), [app hosting](accuracy/hosting.md) and [servers](accuracy/servers.md).
