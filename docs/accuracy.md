# How accurate is Stack Finder?

Stack Finder reads a project's code, works out what it needs, and recommends a tool and plan. It uses facts from vendors' own pages: prices, limits and features. We checked those facts by hand, fixed what was wrong, and checked again.

Checked on 24 December 2026, with six real open source projects.

| | Before the fixes | After the fixes |
|---|---|---|
| Facts checked | 564 | 618 |
| Facts that are right | 485 (86.0%) | 605 (97.9%) |
| Wrong facts marked "verified" (target: 0) | 40 | **9** |
| Facts shown as "unknown" | 51 (9.0%) | 18 (2.9%) |
| Of those, the vendor's pages really do not say | 12 | 14 |
| Sound picks | 1 of 6 | 4 of 6 |
| Average AI cost of a run | $0.0051 (6 runs) | $0.0039 (5 runs) |

**We missed the target: 9 wrong facts are still marked "verified".**

**Two picks are not the cheapest.** For uptime-kuma and Vaultwarden we pick a $4 server that meets their needs. We leave out one from Vultr that would also fit, at $3.50 a month in New Jersey only.

**This is not a blind test.** We used these same six projects to find the bugs, so the "after" numbers show that the fixes worked. A project we have never tried may do worse.

## What is still wrong or missing

- **Nine wrong facts.** Six are Linode's data transfer, which we show in GB when Linode counts in GiB, about 7% more. Our price list was fixed for this on the same day, after these reports were made. For two more, we say Aiven's Free and Developer databases cannot be hosted in Europe. They can. Last, we say Render's free Postgres database sleeps when it is quiet. It does not. It expires after 30 days instead.
- **Four facts we show as unknown, though a vendor page states them.** They are Aiven's price for extra storage, two facts about CockroachDB, and WebSockets on DigitalOcean App Platform.
- **Two needs we cannot show.** Vaultwarden needs HTTPS, and excalidraw-room must run as a single copy.
- **Vaultwarden was not run again on the live service.** Its "after" pick comes from the same rules, run offline.

None of these 13 facts changes a pick. [The detail](accuracy/after.md) has each one, with its quote and link.

## How we measured

- **A fact is right** when the vendor's live page states it and our quote proves it. A true fact with a quote that does not prove it counts as wrong.
- **An unknown is right** only when we found no vendor page that states the answer.
- **Units:** memory in GiB counts as GB. Disk or data transfer in GiB shown as GB is wrong, because 1 GiB is 1.07 GB.
- **A pick is sound** when it meets the project's needs, its bill is right when worked out by hand, and we left out no cheaper plan that fits.
- **After the fixes,** we checked every new or changed fact in full, and a random 1 in 5 of the rest. For the others we only read our quote against our value again.
- **A second reviewer** then checked our work and found eight wrong facts we had missed. They are counted here, but there may be more like them.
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
