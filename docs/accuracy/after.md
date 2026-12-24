# After the fixes: the detail

This is the second check, on the reports made after the fixes. [accuracy.md](../accuracy.md) has the short version.

## Facts

| Area | Facts | Right | Wrong | Wrongly unknown | Could not check |
|---|---|---|---|---|---|
| Databases | 285 | 279 | 3 | 3 | 0 |
| App hosting | 167 | 166 | 0 | 1 | 0 |
| Servers | 166 | 160 | 6 | 0 | 0 |
| All | 618 | 605 | 9 | 4 | 0 |

- **Checked in full:** 150 facts. That is every one that was new or changed, or not right the first time, and three more.
- **Rechecked at random:** 95 of the other 468. One was wrong: Linode's transfer.
- **The other 373** had not changed, so they kept their old result. We only read each quote against its value again. Four turned out wrong: Aiven in Europe, and Linode's transfer.
- **We did not find these ourselves.** A second reviewer found the two Aiven facts and the six Linode facts. The quotes look right, and a different page corrects them. So there may be more like them.
- **GB or GiB.** We count a vendor's GB as GB unless its own page says it means GiB. Railway's price per KB and Aiven's command line guide hint at GiB, but neither says so.
- **Links:** every page we cite loaded on 2026-12-24, and every quote was on its page.
- The server facts come from the uptime-kuma report only.

### Not right yet

| Tool and plan | Fact | We say | The vendor says | Quote | Link | Result |
|---|---|---|---|---|---|---|
| Aiven: free and developer (2 facts) | Hosted in Europe | no, "verified" | Yes. You can choose Europe, but not the exact place. | "As with the Free tier, you can choose the geographical area (Asia Pacific, Australia, Europe or North America), but not the cloud provider or region." | [aiven.io](https://aiven.io/blog/new-developer-tier-for-aiven-for-postgres) | wrong |
| Linode: all three plans (6 facts) | Transfer included, and the price past it | 1000, 2000 and 4000 GB, then $0.005 per GB | The same numbers, but in GiB. Our price list has been fixed since. We have not checked a report made with the fix. | "Certain compute services (Object Storage, Block Storage, and compute network transfer) use the base-2 (binary) conversion" | [techdocs.akamai.com](https://techdocs.akamai.com/cloud-computing/docs/understanding-how-billing-works) | wrong |
| Render Postgres: free | Never sleeps when it is quiet | no, "verified" | It does not sleep. Our quotes prove something else: that it expires after 30 days. We said "no" on purpose, so that a plan that expires is not picked. The reason is good, but the fact is wrong. | "No idle spin-down." | [render.com](https://render.com/articles/do-render-apps-sleep-or-have-cold-starts) | wrong |
| Aiven: startup-4 | Price of extra storage | unknown, "only the signed-in console gives the price" | Its open price list has a rate for this plan. Its price page says "From $0.39 per GB-month". | "disk_space_gb_price_usd":"0.00054" for `startup-4` in `do-nyc` | [price list](https://api.aiven.io/v1/service_types), which needs no sign-in, and [price page](https://aiven.io/pricing.md) | wrongly unknown |
| CockroachDB: standard-2vcpu | LISTEN/NOTIFY | unknown | No | "CockroachDB does not implement this mechanism, so it must be disabled explicitly" | [cockroachlabs.com](https://www.cockroachlabs.com/blog/embedded-durable-execution-dbos-cockroachdb/) | wrongly unknown |
| CockroachDB: standard-2vcpu | What happens past 10 TiB of transfer | unknown | You pay a lower price: $0.08704 per GiB for the next 40 TiB. Our price list holds only one price. | "\|US, Canada, and Europe regions\|$0.09216\|$0.08704\|$0.07168\|$0.0512\|" | [cockroachlabs.com](https://www.cockroachlabs.com/pdf/Consumption_table_pricing.pdf) | wrongly unknown |
| DigitalOcean App Platform: all four plans | Live connections (WebSockets) | unknown | Yes, but only in its own older tutorial, now archived. We found no current page that says so. | "Please verify that the app is able to use `wss` when deploying a new websocket app to app platform." | [docs.digitalocean.com](https://docs.digitalocean.com/developer-center/deploy-an-app-using-websockets-to-app-platform/) | wrongly unknown |

None of these changes a pick.

### Rightly unknown

We looked for a vendor page that states each of these 14 and found none.

| Tool | Fact | Facts | What the pages do say |
|---|---|---|---|
| Aiven | LISTEN/NOTIFY, and locks held for a whole session | 2 | Its [connection pooling page](https://aiven.io/docs/products/postgresql/concepts/pg-connection-pooling) describes a session mode, but names neither |
| Aiven Hobbyist and Startup | Never sleeps when it is quiet | 1 | Only [Free and Developer](https://aiven.io/pricing.md) are described |
| CockroachDB | Is it Postgres? | 1 | Its [compatibility page](https://docs.cockroachlabs.com/docs/stable/postgresql-compatibility) says it speaks the Postgres protocol. It never says it is Postgres |
| CockroachDB | Memory | 1 | The [price page](https://www.cockroachlabs.com/pricing/) sells the plan by processor |
| DigitalOcean Postgres | Never sleeps when it is quiet | 1 | Nothing on its [features](https://docs.digitalocean.com/products/databases/postgresql/details/features/), [limits](https://docs.digitalocean.com/products/databases/postgresql/details/limits/) or [price](https://www.digitalocean.com/pricing/managed-databases) pages |
| Neon Free | Price of the first paid plan | 1 | Launch has [no monthly fee](https://neon.com/pricing). You pay for what you use |
| Heroku, four plans | What happens past the transfer limit | 4 | "[Network bandwidth is soft limited at 2TB per app per month.](https://devcenter.heroku.com/articles/limits)" It does not say what follows |
| Hetzner, three plans | Price of extra transfer | 3 | The [price page](https://www.hetzner.com/cloud/regular-performance) says "€ 1.00 per hour", which cannot be a price for data |

## Project needs

Every file and line the reports give as proof is in the code at that commit. The first checks list each need in full: [databases](databases.md#project-needs), [app hosting](hosting.md#3-project-needs) and [servers](servers.md#project-needs). This is what changed.

| Project | Now right | Still open |
|---|---|---|
| pubplatform | Finds the second process, LISTEN/NOTIFY, and that it must never sleep | Nothing |
| Miniflux | Finds its Dockerfile | Nothing |
| umami | Finds the lock that its migrations take, and that it needs no second process | Nothing |
| excalidraw-room | Needs no database, locks, second process or backups. WebSockets and Docker are nice to have | It must run as one copy. We have no such need to show |
| uptime-kuma | No longer asks about Postgres. Asks "SQLite or MySQL/MariaDB?". Finds the disk it needs, that it must never sleep, and the right Dockerfile, as nice to have | Nothing |
| Vaultwarden | Knows its three database options. Finds the disk it needs, WebSockets and its Dockerfile | It needs HTTPS. We have no such need to show |

WebSockets for uptime-kuma went from must to nice to have. That is fair, because its pages [connect over plain HTTP first](https://github.com/louislam/uptime-kuma/blob/90ad84f78c9f4ae9a00b0dc38cc90496694e6b73/src/mixins/socket.js#L155-L156).

## Picks

All sums use the side project size: 0.5 GB of memory, 0.1 of a processor, 2 GB of storage and 8 GB of transfer a month. It is busy for 270 hours a month, or all 730 when the project must never sleep. The runner-up is the best plan from another vendor.

| Project | Pick | Sum by hand | Runner-up | Sum by hand | Sound |
|---|---|---|---|---|---|
| pubplatform | PlanetScale PS-10 | $10 flat = **$10.00** | Neon Launch 0.25 CU | 0.25 x $0.106 x 730 + 2 x $0.35 = **$20.05** | yes |
| Miniflux | Aiven Developer | $5 flat = **$5.00** | Neon Launch 0.25 CU | 0.25 x $0.106 x 270 + 2 x $0.35 = **$7.86** | yes |
| umami | Fly.io Free, 512 MB | $3.69 + 8 x $0.02 = $3.85, under the $5 that is free = **$0** | Render Free | (8 - 5) x $0.15 = **$0.45** | yes |
| excalidraw-room | Fly.io Free, 512 MB | the same = **$0** | Render Free | the same = **$0.45** | yes |
| uptime-kuma | DigitalOcean 512 MiB | $4 flat = **$4.00** | Linode Nanode 1GB | $5 flat = **$5.00** | not on cost |
| Vaultwarden (offline) | DigitalOcean 512 MiB | $4 flat = **$4.00** | Linode Nanode 1GB | $5 flat = **$5.00** | not on cost |

Every bill matches the report, and so does every sentence about what would change the pick.

**The two server picks would work, but they are not the cheapest.** Vultr's [price list](https://api.vultr.com/v2/plans) has `vc2-1c-0.5gb` at $3.50, with 0.5 GB of memory and 10 GB of disk, in New Jersey only. It fits both projects, and we leave it out. The first check failed the app hosting picks for the same reason.

**Vaultwarden is an offline result.** The service allows 20 runs a day, and this was the 21st. We ran the same rules on this computer, with its new project file and the server facts from the uptime-kuma report. It has no saved report, explanation or setup tip.

Before you follow a pick:

- **Fly.io Free is $0 only if you set it up with care.** It needs a personal account with a card, the $5 not used by other apps, and one machine, not two. The report says so. It does not say that Fly.io's [usual settings](https://docs.fly.io/launch/autostop-autostart) stop the machine when nobody visits. Umami could then miss visits, so turn that off.
- **The app hosting bills have conditions.** Fly.io's $3.69 is for a 30-day month in Ashburn or Secaucus. Render's $0.45 needs a card, and all 5 GB of its free transfer unused. Neither includes the database umami needs.
- **Miniflux opens more connections than Aiven Developer allows.** It opens [up to 20](https://github.com/miniflux/v2/blob/09473722554f9996a22b9abbcea1ad75f68c2e52/internal/config/options.go#L179-L181), and the plan allows [15, some of them reserved](https://aiven.io/docs/products/postgresql/reference/pg-connection-limits). Lower `DATABASE_MAX_CONNS`. The report does not say this.
- **512 MiB is the whole server.** For uptime-kuma and Vaultwarden, that leaves no memory for the system itself.
