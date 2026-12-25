# After the fixes: databases, app hosting and servers

This is the last check, on six live reports made on 24 December 2026 after three rounds of fixes. [accuracy.md](../accuracy.md) has the short version. The four newer kinds of tool are in [their own file](after-new-kinds.md).

We have not counted these facts again since. What we fixed later is marked "fixed since".

## Facts

| Area | Facts | Right | Wrong | Wrongly unknown | Could not check |
|---|---|---|---|---|---|
| Databases | 343 | 341 | 0 | 2 | 0 |
| App hosting | 204 | 204 | 0 | 0 | 0 |
| Servers | 178 | 178 | 0 | 0 | 0 |
| All | 725 | 723 | 0 | 2 | 0 |

- **Checked in full:** the 174 facts that were new or changed since the count before.
- **The other 551** kept their earlier result. We checked each quote against its page again. We also looked for other pages from the same vendor that correct it on regions, units, what is included, or price by region.
- **The reports match the price list.** We checked the list first. Every value, quote and link in the six reports is the same as in the list.
- **No second reviewer** went over this count. Earlier, one found eight wrong facts that we had missed: the quote looked right, and a different page corrected it. So there may be more like them.
- **GB or GiB.** We count a vendor's GB as GB unless its own page says it means GiB. Railway's price per KB hints at GiB, but does not say so.
- **Links:** every page we cite loaded on 2026-12-24, and every quote was on its page.

### Not right in this check, fixed since

The price list can now hold prices that go down in steps, and it has all four of CockroachDB's.

| Tool and plan | Fact | We say | The vendor says | Quote | Link | Result |
|---|---|---|---|---|---|---|
| CockroachDB: Standard, and Standard in Ireland (2 facts) | What happens past 10 TiB of transfer | unknown | You pay a lower price: $0.08704 per GiB for the next 40 TiB, then $0.07168, then $0.0512. Our price list held only one price. | "\|US, Canada, and Europe regions\|$0.09216\|$0.08704\|$0.07168\|$0.0512\|" | [cockroachlabs.com](https://www.cockroachlabs.com/pdf/Consumption_table_pricing.pdf) | wrongly unknown |

**Bills for Europe, fixed since.** In this check PlanetScale PS-5 and Fly.io's two Free plans were listed once, at the US price. They now have a European price too, used when a project must stay in Europe. PS-5 costs the same $5 in Dublin, but extra storage there is [$0.138 per GB](https://api.planetscale.com/www/storage-rates?region=eu-west), not $0.125. Fly.io's machines cost about 15% more in Frankfurt, so there the free $5 runs out sooner.

None of these changed a pick here.

### Rightly unknown

We looked for a vendor page that states each of these 14 and found none.

| Tool | Fact | Facts | What the pages do say |
|---|---|---|---|
| Aiven | LISTEN/NOTIFY, and locks held for a whole session | 2 | Its [connection pooling page](https://aiven.io/docs/products/postgresql/concepts/pg-connection-pooling) describes a session mode, but names neither |
| Aiven Hobbyist and Startup | Stays on all the time | 1 | Only [Free and Developer](https://aiven.io/pricing.md) are described |
| Aiven Free and Developer | Hosted in the US | 1 | You can choose [North America](https://aiven.io/blog/new-developer-tier-for-aiven-for-postgres), but not a country |
| CockroachDB | Is it Postgres? | 1 | Its [compatibility page](https://docs.cockroachlabs.com/docs/stable/postgresql-compatibility) says it speaks the Postgres protocol. It never says it is Postgres |
| CockroachDB, two plans | Memory | 2 | The [price page](https://www.cockroachlabs.com/pricing/) sells the plan by processor |
| CockroachDB | Stays on all the time | 1 | It says an idle cluster [is still charged for](https://www.cockroachlabs.com/pricing/), not whether it sleeps. An older product's guide says it does |
| DigitalOcean Postgres | Stays on all the time | 1 | Nothing on its [features](https://docs.digitalocean.com/products/databases/postgresql/details/features/), [limits](https://docs.digitalocean.com/products/databases/postgresql/details/limits/) or [price](https://www.digitalocean.com/pricing/managed-databases) pages |
| Neon Free | Price of the first paid plan | 1 | Launch has [no monthly fee](https://neon.com/pricing). You pay for what you use |
| Heroku, four plans | What happens past the transfer limit | 4 | "[Network bandwidth is soft limited at 2TB per app per month.](https://devcenter.heroku.com/articles/limits)" It does not say what follows |

## Project needs

Every file and line the reports give as proof is in the code at that commit. The first checks list each need in full: [databases](databases.md#project-needs), [app hosting](hosting.md#3-project-needs) and [servers](servers.md#project-needs). This is what changed. The last six reports find the same needs from the same code as the count before.

| Project | Now right | Still open |
|---|---|---|
| pubplatform | Finds the second process, LISTEN/NOTIFY, and that it must stay on | Nothing |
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
| uptime-kuma | Vultr `vc2-1c-0.5gb` | $3.50 flat = **$3.50** | DigitalOcean 512 MiB | $4 flat = **$4.00** | yes |
| Vaultwarden | Vultr `vc2-1c-0.5gb` | the same = **$3.50** | DigitalOcean 512 MiB | the same = **$4.00** | yes |

We worked out the bill of every plan in every report separately, not only these. All of them match, and no listed plan that fits is cheaper than its pick. Every sentence about what would change a pick is right too.

**Three small servers are left out on purpose.** Vultr sells one at $2.50 and Lightsail one at $3.50, but neither has an IPv4 address, so many visitors could not reach it. Vultr's free server is given [at random to people who apply](https://www.vultr.com/free-tier-program/).

Before you follow a pick:

- **Fly.io Free is $0 only if you set it up with care.** It needs a personal account with a card, the $5 not used by other apps, and one machine, not two. Fly.io's [usual settings](https://docs.fly.io/launch/autostop-autostart) also stop the machine when nobody visits, so turn that off. The report says so.
- **The app hosting bills have conditions.** Fly.io's $3.69 is for a 30-day month in Ashburn or Secaucus. Render's $0.45 needs a card, and all 5 GB of its free transfer unused. Neither includes the database umami needs.
- **Miniflux opens more connections than Aiven Developer allows.** It opens [up to 20](https://github.com/miniflux/v2/blob/09473722554f9996a22b9abbcea1ad75f68c2e52/internal/config/options.go#L179-L181), and the plan allows [15, some of them reserved](https://aiven.io/docs/products/postgresql/reference/pg-connection-limits). Lower `DATABASE_MAX_CONNS`. That report did not say this. Fixed since: Aiven's connection limits are now shown beside the plan.
- **The $3.50 Vultr server is a tight fit.** Its 512 MB is the whole server, so uptime-kuma and Vaultwarden leave no memory for the system itself. Vultr's [FAQ](https://www.vultr.com/resources/faq/) says it is for "early development and testing", and allows 5 per account. If you keep passwords on it, think about the next size up, at $5.
- **One setup tip had the wrong link.** The uptime-kuma tip said the Vultr server cannot be ordered through the API. That is true, but the page it linked to does not say so. The FAQ does. Fixed since: the FAQ is now our proof for it, shown beside the pick.
