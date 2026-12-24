# How accurate is Stack Finder?

Stack Finder reads a project's code, works out what it needs, and recommends a tool and plan. It uses facts from vendors' own pages: prices, limits and features. We checked those facts by hand, fixed what was wrong, and checked again. It took three rounds of fixes.

Checked on 24 December 2026, with six real open source projects.

| | Before the fixes | After the fixes |
|---|---|---|
| Facts checked | 564 | 725 |
| Facts that are right | 485 (86.0%) | 723 (99.7%) |
| Wrong facts marked "verified" (target: 0) | 40 | **0 found** |
| Facts shown as "unknown" | 51 (9.0%) | 16 (2.2%) |
| Of those, the vendor's pages really do not say | 12 | 14 |
| Sound picks | 1 of 6 | 6 of 6 |
| Average AI cost of a run | $0.0051 (6 runs) | $0.0053 (6 runs) |

**We found no wrong fact in the last check, but there may still be some.** No second reviewer went over the last count. After the first round of fixes, a second reviewer found eight wrong facts that we had missed.

**This is not a blind test.** We used these same six projects to find the bugs, so the "after" numbers show that the fixes worked. A project we have never tried may do worse.

## What is still wrong or missing

- **Two facts we show as unknown, though the vendor states them.** Both are what CockroachDB charges for data transfer past 10 TiB a month. Its price drops in steps, and our price list can hold only one price.
- **Three plans can show too low a bill in Europe.** PlanetScale PS-5 and Fly.io's two Free plans are listed once, at the US price. Past what they include, Europe can cost more.
- **Two needs we cannot show.** Vaultwarden needs HTTPS, and excalidraw-room must run as a single copy.
- **Two picks are for a small Vultr server at $3.50 a month.** It fits uptime-kuma and Vaultwarden on paper and costs the least. But Vultr means it for early development and testing, and sells it in New Jersey only. The next one costs $4.

None of the first three changes a pick. [The detail](accuracy/after.md) has the quotes, links and sums.

## How we measured

- **A fact is right** when the vendor's live page states it and our quote proves it. A true fact with a quote that does not prove it counts as wrong.
- **An unknown is right** only when we found no vendor page that states the answer.
- **Units:** memory in GiB counts as GB. Disk or data transfer in GiB shown as GB is wrong, because 1 GiB is 1.07 GB.
- **A pick is sound** when it meets the project's needs, its bill is right when worked out by hand, and we left out no cheaper plan that fits.
- **The three rounds:** the first fixed what the first check found. We counted again, and 9 wrong facts were left. The second round fixed those, and a third check found 4 more. The third round fixed those.
- **In the last count,** we checked all 174 new or changed facts in full. The other 551 kept their earlier result. For those we checked that each quote is still on its page, and looked for other pages from the same vendor that correct it.
- **AI cost** is what each run spent. Runs reuse facts already on file, so reading a vendor for the first time costs more.
- **One fact can cover several plans.** The fixes also added facts, so the two totals differ.

The projects, at the commit we read:

| Project | We looked for | Commit |
|---|---|---|
| [knowledgefutures/pubplatform](https://github.com/knowledgefutures/pubplatform/tree/b267d454285bedcdffa6441ae5b40a2c7cfd95a4) | a database | `b267d454` |
| [miniflux/v2](https://github.com/miniflux/v2/tree/09473722554f9996a22b9abbcea1ad75f68c2e52) | a database | `09473722` |
| [umami-software/umami](https://github.com/umami-software/umami/tree/71b7be542490e6b7b342e4cf6873af592fbc1833) | app hosting | `71b7be54` |
| [excalidraw/excalidraw-room](https://github.com/excalidraw/excalidraw-room/tree/03ff435860b508d7cd9e005cfc90f7977ae2a593) | app hosting | `03ff4358` |
| [louislam/uptime-kuma](https://github.com/louislam/uptime-kuma/tree/90ad84f78c9f4ae9a00b0dc38cc90496694e6b73) | a server | `90ad84f7` |
| [dani-garcia/vaultwarden](https://github.com/dani-garcia/vaultwarden/tree/7a10c27a9591567906f90071b7bf0f6370a3a64f) | a server | `7a10c27a` |

Every fact from before the fixes is listed in the first checks: [databases](accuracy/databases.md), [app hosting](accuracy/hosting.md) and [servers](accuracy/servers.md).
