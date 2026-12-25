# Accuracy check: app hosting

We checked every app hosting fact in the saved reports for `umami-software/umami` and `excalidraw/excalidraw-room` against the live vendor pages.

This is the check from **before** the fixes. For the check after them, see [accuracy.md](../accuracy.md).

## 1. Totals

| Facts | Right | Wrong | Wrongly unknown | Could not check |
|---|---|---|---|---|
| 148 | 135 | 11 | 2 | 0 |

Checked on 2026-12-24.

Wrong facts marked verified: 11

Facts we show as unknown: 6

Sound picks: 0 of 2

## 2. Problems

Every price has the right number. Eight wrong facts, all DigitalOcean transfer, use the wrong unit. One describes the wrong case, and two are true but have a quote that does not prove them.

| ID | Tool and plans | Fact | Our value | Vendor's value | Quote | Link | Date | Result | Cause |
|---|---|---|---|---|---|---|---|---|---|
| 6 | digitalocean-app-platform: s-1vcpu-0.5gb, s-1vcpu-1gb-fixed, s-1vcpu-2gb, s-2vcpu-4gb | feature.websockets | unknown | true | "Please verify that the app is able to use `wss` when deploying a new websocket app to app platform." | [page](https://docs.digitalocean.com/developer-center/deploy-an-app-using-websockets-to-app-platform/) | 2026-12-24 | wrongly unknown | DigitalOcean's own tutorial deploys a WebSocket app to App Platform. The link opens its GitHub copy, which is archived, so this proof is older. We never read this page. File: `api/src/stack_finder/prices/lists/app_hosting.toml` (sources) |
| 8 | digitalocean-app-platform: s-1vcpu-0.5gb | limit.transfer_gb | 50 GB | 50 GiB (53.7 GB) | "\| `apps-s-1vcpu-0.5gb` \| 1 shared \| 512 MiB \| 50 GiB per month \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong | Wrong unit: DigitalOcean gives GiB and we show the same number as GB, about 7% too low. File: `api/src/stack_finder/prices/lists/app_hosting.toml` |
| 12 | digitalocean-app-platform: s-1vcpu-0.5gb | price.transfer | $0.02 per GB | $0.02 per GiB | "Additional outbound transfer is billed at $0.02 per GiB." | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong | Wrong unit: DigitalOcean charges per GiB. Our label says so, but the page shows "per GB" and the bill charges per GB, about 7% too much for each extra GB. Files: `api/src/stack_finder/prices/lists/app_hosting.toml`, `web/src/facts.ts` |
| 14 | digitalocean-app-platform: s-1vcpu-1gb-fixed | limit.transfer_gb | 100 GB | 100 GiB (107.4 GB) | "\| `apps-s-1vcpu-1gb-fixed` \| 1 shared \| 1 GiB \| 100 GiB per month \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong | Wrong unit: DigitalOcean gives GiB and we show the same number as GB, about 7% too low. File: `api/src/stack_finder/prices/lists/app_hosting.toml` |
| 18 | digitalocean-app-platform: s-1vcpu-1gb-fixed | price.transfer | $0.02 per GB | $0.02 per GiB | "Additional outbound transfer is billed at $0.02 per GiB." | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong | Wrong unit: DigitalOcean charges per GiB. Our label says so, but the page shows "per GB" and the bill charges per GB, about 7% too much for each extra GB. Files: `api/src/stack_finder/prices/lists/app_hosting.toml`, `web/src/facts.ts` |
| 20 | digitalocean-app-platform: s-1vcpu-2gb | limit.transfer_gb | 200 GB | 200 GiB (214.7 GB) | "\| `apps-s-1vcpu-2gb` \| 1 shared \| 2 GiB \| 200 GiB per month \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong | Wrong unit: DigitalOcean gives GiB and we show the same number as GB, about 7% too low. File: `api/src/stack_finder/prices/lists/app_hosting.toml` |
| 24 | digitalocean-app-platform: s-1vcpu-2gb | price.transfer | $0.02 per GB | $0.02 per GiB | "Additional outbound transfer is billed at $0.02 per GiB." | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong | Wrong unit: DigitalOcean charges per GiB. Our label says so, but the page shows "per GB" and the bill charges per GB, about 7% too much for each extra GB. Files: `api/src/stack_finder/prices/lists/app_hosting.toml`, `web/src/facts.ts` |
| 26 | digitalocean-app-platform: s-2vcpu-4gb | limit.transfer_gb | 250 GB | 250 GiB (268.4 GB) | "\| `apps-s-2vcpu-4gb` \| 2 shared \| 4 GiB \| 250 GiB per month \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong | Wrong unit: DigitalOcean gives GiB and we show the same number as GB, about 7% too low. File: `api/src/stack_finder/prices/lists/app_hosting.toml` |
| 30 | digitalocean-app-platform: s-2vcpu-4gb | price.transfer | $0.02 per GB | $0.02 per GiB | "Additional outbound transfer is billed at $0.02 per GiB." | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong | Wrong unit: DigitalOcean charges per GiB. Our label says so, but the page shows "per GB" and the bill charges per GB, about 7% too much for each extra GB. Files: `api/src/stack_finder/prices/lists/app_hosting.toml`, `web/src/facts.ts` |
| 37 | fly-io: shared-1x-1gb, shared-1x-256mb, shared-1x-512mb, shared-2x-2gb | feature.websockets | unknown | true | "WebSockets work on Fly.io without extra configuration." | [page](https://docs.fly.io/networking/websockets) | 2026-12-24 | wrongly unknown | We never read this page: it is not among Fly.io's sources. File: `api/src/stack_finder/prices/lists/app_hosting.toml` (sources) |
| 55 | heroku: basic, eco, performance-m, standard-2x | feature.websockets | true | true | "For more details on the WebSocket protocol refer to RFC 6455, which is the version supported on Heroku." | [page](https://devcenter.heroku.com/articles/websockets) | 2026-12-24 | wrong | Quote does not prove it. The value is true, but our quote, "which is the version supported on Heroku", never says what is supported, and we file it under "Table of Contents". The page, titled "WebSockets on Heroku", does. File: `api/src/stack_finder/prices/lists/app_hosting.toml` |
| 61 | heroku: eco | feature.background_workers | true | false beside a web app; true for an app with only a worker | "In addition to the web dyno sleeping, if you have a worker Eco dyno, it also sleeps." | [page](https://devcenter.heroku.com/articles/eco-dyno-hours) | 2026-12-24 | wrong | Wrong case. The need is "a second process that is always running", beside the web app. Our quote covers apps with no web process, and our own note says the worker sleeps. File: `api/src/stack_finder/prices/lists/app_hosting.toml` |
| 115 | render: 0.5c-512mb, 1c-2g, 2c-4g | feature.always_on | true | true | "To remove the Free instance limitations described below, you can upgrade your service to any paid compute plan." | [page](https://render.com/docs/free) | 2026-12-24 | wrong | Quote does not prove it. The value is true, but our quote says any web service runs continuously, which is false for Free. It does not name paid plans. File: `api/src/stack_finder/prices/lists/app_hosting.toml` |

### Right, with a condition

- **Render transfer allowance (123, 128, 134, 144).** The 5 GB belongs to the whole Hobby workspace, not to each service. Our quote names Hobby and our bills add no workspace fee, so 5 GB is the right number. A Pro workspace gets 25 GB. The report should say this.

### Left out of the reports

These are not rows in the fact list, so they are not in the totals.

- **Fly.io's Free plan.** It gives "[$5 of usage every month](https://docs.fly.io/about/free-plan)" to a personal account with a card. Going over $5 bills the whole month. `prices/lists/app_hosting.toml` leaves it out on purpose, but it changes both picks. See part 4.
- **Render Free's processor.** Render lists it as "[0.1 CPU](https://render.com/docs/compute-plans)". We show no processor limit. Our side project size assumes exactly 0.1, and up to 0.25.
- **Railway Free and Northflank Sandbox.** Both cost $0 and are also left out. Railway's sleeps. Northflank's is "[Always on, no sleeping](https://northflank.com/pricing)", but it does not say which container sizes are free.
- **DigitalOcean storage mounts.** Fact 4 is right today. DigitalOcean can now [mount network storage](https://docs.digitalocean.com/products/app-platform/how-to/mount-nfs-shares/), but only in private preview and in four regions.

## 3. Project needs

| Project | Need | We said | The code says | File and line (link at the commit we read) | Result |
|---|---|---|---|---|---|
| umami | Postgres | must | Prisma is set to Postgres | [prisma/schema.prisma:8](https://github.com/umami-software/umami/blob/71b7be542490e6b7b342e4cf6873af592fbc1833/prisma/schema.prisma#L8) | right |
| umami | Locks held for a whole session | unknown | Yes, at startup. It runs `prisma migrate deploy`, and Prisma [takes an advisory lock](https://www.prisma.io/docs/orm/prisma-migrate/workflows/development-and-production#advisory-locking) for that command. A database need, so it does not change this pick | [scripts/check-db.js:76](https://github.com/umami-software/umami/blob/71b7be542490e6b7b342e4cf6873af592fbc1833/scripts/check-db.js#L76) | wrongly unknown |
| umami | A second process that is always running | unknown | No. The container runs setup scripts, then one server | [scripts/start-docker.sh:21](https://github.com/umami-software/umami/blob/71b7be542490e6b7b342e4cf6873af592fbc1833/scripts/start-docker.sh#L21) | wrongly unknown |
| umami | Runs a Dockerfile | nice | It has a Dockerfile, and also documents running without one | [Dockerfile:7](https://github.com/umami-software/umami/blob/71b7be542490e6b7b342e4cf6873af592fbc1833/Dockerfile#L7), [README.md:67](https://github.com/umami-software/umami/blob/71b7be542490e6b7b342e4cf6873af592fbc1833/README.md#L67) | right |
| umami | Automatic backups | nice (a guess) | The code does not say | None | right |
| umami | Never sleeps when it is quiet | unknown, with a question | The code sets no rule. It does take hits sent by visitors' browsers, so sleeping matters here | [src/tracker/index.ts:511](https://github.com/umami-software/umami/blob/71b7be542490e6b7b342e4cf6873af592fbc1833/src/tracker/index.ts#L511) | right |
| umami | Monthly budget | unknown, with a question | The code cannot say | None | right |
| excalidraw-room | Postgres | unknown | No. The only source file uses no database, and no database package is listed | [src/index.ts:1](https://github.com/excalidraw/excalidraw-room/blob/03ff435860b508d7cd9e005cfc90f7977ae2a593/src/index.ts#L1), [package.json:2](https://github.com/excalidraw/excalidraw-room/blob/03ff435860b508d7cd9e005cfc90f7977ae2a593/package.json#L2) | wrongly unknown |
| excalidraw-room | Locks held for a whole session | unknown | No. There is no database | [src/index.ts:1](https://github.com/excalidraw/excalidraw-room/blob/03ff435860b508d7cd9e005cfc90f7977ae2a593/src/index.ts#L1) | wrongly unknown |
| excalidraw-room | A second process that is always running | unknown | No. One server is the whole app | [package.json:32](https://github.com/excalidraw/excalidraw-room/blob/03ff435860b508d7cd9e005cfc90f7977ae2a593/package.json#L32) | wrongly unknown |
| excalidraw-room | Live connections (WebSockets) | must | Live connections, yes. WebSockets, preferred: the server also allows plain HTTP polling, so this should be nice | [package.json:18](https://github.com/excalidraw/excalidraw-room/blob/03ff435860b508d7cd9e005cfc90f7977ae2a593/package.json#L18), [src/index.ts:43](https://github.com/excalidraw/excalidraw-room/blob/03ff435860b508d7cd9e005cfc90f7977ae2a593/src/index.ts#L43) | wrong |
| excalidraw-room | Runs a Dockerfile | must | It has a Dockerfile, but also runs without one, so this should be nice. Every tool passes, so the pick does not change | [Dockerfile:1](https://github.com/excalidraw/excalidraw-room/blob/03ff435860b508d7cd9e005cfc90f7977ae2a593/Dockerfile#L1), [README.md:26](https://github.com/excalidraw/excalidraw-room/blob/03ff435860b508d7cd9e005cfc90f7977ae2a593/README.md#L26) | wrong |
| excalidraw-room | Automatic backups | nice (a guess) | Nothing to back up. It keeps no data | [src/index.ts:42](https://github.com/excalidraw/excalidraw-room/blob/03ff435860b508d7cd9e005cfc90f7977ae2a593/src/index.ts#L42) | wrong |
| excalidraw-room | Never sleeps when it is quiet | unknown, with a question | The code does not say | None | right |
| excalidraw-room | Monthly budget | unknown, with a question | The code cannot say | None | right |

**Missed need:** excalidraw-room must run as one copy. It keeps its rooms in memory and sets up no way to share them ([src/index.ts:42](https://github.com/excalidraw/excalidraw-room/blob/03ff435860b508d7cd9e005cfc90f7977ae2a593/src/index.ts#L42)). Its production settings also ask for one copy ([pm2.production.json:11](https://github.com/excalidraw/excalidraw-room/blob/03ff435860b508d7cd9e005cfc90f7977ae2a593/pm2.production.json#L11)). We missed no hosting need for umami.

## 4. Picks

### Where the $0.45 comes from

Render Free costs $0 and includes 5 GB of data transfer. The side project size assumes 8 GB, so (8 - 5) x $0.15 = **$0.45**. The 8 GB is our guess, not a measurement. In our own likely range of 2 to 30 GB, the bill runs from $0 to $3.75.

This is for a Hobby workspace with all 5 GB still unused, and it needs a card on file. Without one, Render stops the service for the rest of the month after 5 GB.

### The cheaper option we left out

Fly.io's Free plan covers $5 of usage a month for a personal account with a card. One 512 MB machine running all month in Ashburn, with 8 GB of transfer, comes to $3.85, so the bill is **$0**. Two conditions matter:

- The $5 must not already be used by other apps.
- Fly.io [creates 2 machines by default](https://docs.fly.io/about/free-plan). It must be set up with `fly deploy --ha=false`. Two machines running all month cost (2 x $3.69) + $0.16 = $7.54, which is over $5 and billed in full.

### umami: not sound

- **Pick:** Render Free, $0 + $0.45 = **$0.45**. Our sum is right.
- **Runner-up:** Fly.io 512 MB, $3.69 + (8 x $0.02) = **$3.85**. Our sum is right at standard rates.
- **It is not the cheapest.** The runner-up costs $0 on Fly.io's Free plan, under the conditions above. It can also stay on all the time, with automatic stopping turned off.
- **Sleep hurts this app.** Render Free sleeps after 15 quiet minutes and takes about one minute to wake. Umami records visits sent from other sites, and its tracker ignores a failed send ([src/tracker/index.ts:529](https://github.com/umami-software/umami/blob/71b7be542490e6b7b342e4cf6873af592fbc1833/src/tracker/index.ts#L529)). Visits after a quiet spell could be lost. We did not test this. We showed sleeping as an open question, then picked a plan that sleeps.
- **The database is extra.** The $0.45 covers hosting only. A free Render Postgres database expires after 30 days.
- **Setup tip:** true and the link is right, but umami already keeps its data in Postgres. Adding a card, or the 30-day database limit, would help more.
- **Flip sentence:** right. At 0.51 GB of memory, Render Free no longer fits. Fly.io 1 GB is next at $6.70 + $0.16 = $6.86, ahead of Railway Hobby at $7.50.

### excalidraw-room: not sound on cost, but it would work

- **Pick:** Render Free, $0 + $0.45 = **$0.45**. Our sum is right.
- **Runner-up:** Heroku Eco, $5 flat with 8 GB well under 2 TB = **$5.00**. Our sum is right, but it is the wrong runner-up. Fly.io 512 MB costs $3.85 and was dropped because we made WebSockets a must and wrongly showed Fly.io's as unknown.
- **It is not the cheapest.** Fly.io costs $0 under the conditions above, and one machine is also what this app needs. At standard rates, Render Free would still win.
- **Sleep matters less here.** The app stores nothing, and messages from connected people keep Render awake. The first person to join after a quiet spell waits about one minute.
- **Explanation:** it never says that the picked plan sleeps. It should.
- **Setup tip:** true and the link is right, but this app stores no data, so it does not help.
- **Flip sentence:** wrong. At 0.51 GB of memory, it names Railway Hobby at (0.51 x $10) + (0.1 x $20) + (8 x $0.05) = $7.50. With either WebSockets mistake fixed, Fly.io 1 GB wins at $6.86.

## 5. All facts

Quotes leave out link and bold formatting. For the Heroku facts we rightly show as unknown, the quote gives the limit but not what happens past it.

| ID | Tool and plans | Fact | Our value | Vendor's value | Quote | Link | Date | Result |
|---|---|---|---|---|---|---|---|---|
| 1 | digitalocean-app-platform: s-1vcpu-0.5gb, s-1vcpu-1gb-fixed, s-1vcpu-2gb, s-2vcpu-4gb | feature.background_workers | true | true | "Create and configure background workers in App Platform." | [page](https://docs.digitalocean.com/products/app-platform/how-to/manage-workers/) | 2026-12-24 | right |
| 2 | digitalocean-app-platform: s-1vcpu-0.5gb, s-1vcpu-1gb-fixed, s-1vcpu-2gb, s-2vcpu-4gb | feature.docker | true | true | "You can provide a Dockerfile for DigitalOcean to use in the build process" | [page](https://docs.digitalocean.com/products/app-platform/details/features/) | 2026-12-24 | right |
| 3 | digitalocean-app-platform: s-1vcpu-0.5gb, s-1vcpu-1gb-fixed, s-1vcpu-2gb, s-2vcpu-4gb | feature.eu_region | true | true | "\| App Type \| NYC \| AMS \| SFO \|"<br>"\| Dynamic \| ✓ \| ✓ \| ✓ \|" | [page](https://docs.digitalocean.com/products/app-platform/details/availability/) | 2026-12-24 | right |
| 4 | digitalocean-app-platform: s-1vcpu-0.5gb, s-1vcpu-1gb-fixed, s-1vcpu-2gb, s-2vcpu-4gb | feature.persistent_disk | false | false | "The host instances running App Platform containers do not provide persistent data storage." | [page](https://docs.digitalocean.com/products/app-platform/details/limits/) | 2026-12-24 | right |
| 5 | digitalocean-app-platform: s-1vcpu-0.5gb, s-1vcpu-1gb-fixed, s-1vcpu-2gb, s-2vcpu-4gb | feature.us_region | true | true | "\| App Type \| NYC \| AMS \| SFO \|"<br>"\| Dynamic \| ✓ \| ✓ \| ✓ \|" | [page](https://docs.digitalocean.com/products/app-platform/details/availability/) | 2026-12-24 | right |
| 6 | digitalocean-app-platform: s-1vcpu-0.5gb, s-1vcpu-1gb-fixed, s-1vcpu-2gb, s-2vcpu-4gb | feature.websockets | unknown | true | "Please verify that the app is able to use `wss` when deploying a new websocket app to app platform." | [page](https://docs.digitalocean.com/developer-center/deploy-an-app-using-websockets-to-app-platform/) | 2026-12-24 | wrongly unknown |
| 7 | digitalocean-app-platform: s-1vcpu-0.5gb | limit.memory_gb | 0.5 GB | 512 MiB | "\| `apps-s-1vcpu-0.5gb` \| 1 shared \| 512 MiB \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 8 | digitalocean-app-platform: s-1vcpu-0.5gb | limit.transfer_gb | 50 GB | 50 GiB (53.7 GB) | "\| `apps-s-1vcpu-0.5gb` \| 1 shared \| 512 MiB \| 50 GiB per month \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong |
| 9 | digitalocean-app-platform: s-1vcpu-0.5gb | limit.vcpu | 1 vCPU | 1 vCPU | "\| `apps-s-1vcpu-0.5gb` \| 1 shared \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 10 | digitalocean-app-platform: s-1vcpu-0.5gb | past.transfer_gb | pay_as_you_go | pay_as_you_go | "Additional outbound transfer is billed at $0.02 per GiB." | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 11 | digitalocean-app-platform: s-1vcpu-0.5gb | price.base | $5.00 a month | $5.00 a month | "\| `apps-s-1vcpu-0.5gb` \| 1 shared \| 512 MiB \| 50 GiB per month \| $5.00 per month \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 12 | digitalocean-app-platform: s-1vcpu-0.5gb | price.transfer | $0.02 per GB | $0.02 per GiB | "Additional outbound transfer is billed at $0.02 per GiB." | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong |
| 13 | digitalocean-app-platform: s-1vcpu-1gb-fixed | limit.memory_gb | 1 GB | 1 GiB | "\| `apps-s-1vcpu-1gb-fixed` \| 1 shared \| 1 GiB \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 14 | digitalocean-app-platform: s-1vcpu-1gb-fixed | limit.transfer_gb | 100 GB | 100 GiB (107.4 GB) | "\| `apps-s-1vcpu-1gb-fixed` \| 1 shared \| 1 GiB \| 100 GiB per month \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong |
| 15 | digitalocean-app-platform: s-1vcpu-1gb-fixed | limit.vcpu | 1 vCPU | 1 vCPU | "\| `apps-s-1vcpu-1gb-fixed` \| 1 shared \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 16 | digitalocean-app-platform: s-1vcpu-1gb-fixed | past.transfer_gb | pay_as_you_go | pay_as_you_go | "Additional outbound transfer is billed at $0.02 per GiB." | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 17 | digitalocean-app-platform: s-1vcpu-1gb-fixed | price.base | $10.00 a month | $10.00 a month | "\| `apps-s-1vcpu-1gb-fixed` \| 1 shared \| 1 GiB \| 100 GiB per month \| $10.00 per month \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 18 | digitalocean-app-platform: s-1vcpu-1gb-fixed | price.transfer | $0.02 per GB | $0.02 per GiB | "Additional outbound transfer is billed at $0.02 per GiB." | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong |
| 19 | digitalocean-app-platform: s-1vcpu-2gb | limit.memory_gb | 2 GB | 2 GiB | "\| `apps-s-1vcpu-2gb` \| 1 shared \| 2 GiB \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 20 | digitalocean-app-platform: s-1vcpu-2gb | limit.transfer_gb | 200 GB | 200 GiB (214.7 GB) | "\| `apps-s-1vcpu-2gb` \| 1 shared \| 2 GiB \| 200 GiB per month \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong |
| 21 | digitalocean-app-platform: s-1vcpu-2gb | limit.vcpu | 1 vCPU | 1 vCPU | "\| `apps-s-1vcpu-2gb` \| 1 shared \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 22 | digitalocean-app-platform: s-1vcpu-2gb | past.transfer_gb | pay_as_you_go | pay_as_you_go | "Additional outbound transfer is billed at $0.02 per GiB." | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 23 | digitalocean-app-platform: s-1vcpu-2gb | price.base | $25.00 a month | $25.00 a month | "\| `apps-s-1vcpu-2gb` \| 1 shared \| 2 GiB \| 200 GiB per month \| $25.00 per month \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 24 | digitalocean-app-platform: s-1vcpu-2gb | price.transfer | $0.02 per GB | $0.02 per GiB | "Additional outbound transfer is billed at $0.02 per GiB." | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong |
| 25 | digitalocean-app-platform: s-2vcpu-4gb | limit.memory_gb | 4 GB | 4 GiB | "\| `apps-s-2vcpu-4gb` \| 2 shared \| 4 GiB \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 26 | digitalocean-app-platform: s-2vcpu-4gb | limit.transfer_gb | 250 GB | 250 GiB (268.4 GB) | "\| `apps-s-2vcpu-4gb` \| 2 shared \| 4 GiB \| 250 GiB per month \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong |
| 27 | digitalocean-app-platform: s-2vcpu-4gb | limit.vcpu | 2 vCPU | 2 vCPU | "\| `apps-s-2vcpu-4gb` \| 2 shared \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 28 | digitalocean-app-platform: s-2vcpu-4gb | past.transfer_gb | pay_as_you_go | pay_as_you_go | "Additional outbound transfer is billed at $0.02 per GiB." | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 29 | digitalocean-app-platform: s-2vcpu-4gb | price.base | $50.00 a month | $50.00 a month | "\| `apps-s-2vcpu-4gb` \| 2 shared \| 4 GiB \| 250 GiB per month \| $50.00 per month \|" | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | right |
| 30 | digitalocean-app-platform: s-2vcpu-4gb | price.transfer | $0.02 per GB | $0.02 per GiB | "Additional outbound transfer is billed at $0.02 per GiB." | [page](https://docs.digitalocean.com/products/app-platform/details/pricing/) | 2026-12-24 | wrong |
| 31 | fly-io: shared-1x-1gb, shared-1x-256mb, shared-1x-512mb, shared-2x-2gb | feature.always_on | true | true | "an always-on Machine costs slightly more in a 31-day month" | [page](https://fly.io/docs/about/pricing/) | 2026-12-24 | right |
| 32 | fly-io: shared-1x-1gb, shared-1x-256mb, shared-1x-512mb, shared-2x-2gb | feature.background_workers | true | true | "Every defined process runs in its own Fly Machine(s) within the app" | [page](https://docs.fly.io/apps/processes) | 2026-12-24 | right |
| 33 | fly-io: shared-1x-1gb, shared-1x-256mb, shared-1x-512mb, shared-2x-2gb | feature.docker | true | true | "Deploy an app from your own Dockerfile on Fly.io with fly launch" | [page](https://docs.fly.io/languages-and-frameworks/dockerfile) | 2026-12-24 | right |
| 34 | fly-io: shared-1x-1gb, shared-1x-256mb, shared-1x-512mb, shared-2x-2gb | feature.eu_region | true | true | "\| fra \| Frankfurt, Germany \|" | [page](https://docs.fly.io/reference/regions) | 2026-12-24 | right |
| 35 | fly-io: shared-1x-1gb, shared-1x-256mb, shared-1x-512mb, shared-2x-2gb | feature.persistent_disk | true | true | "Fly Volumes are local persistent storage for Fly Machines." | [page](https://docs.fly.io/volumes/overview) | 2026-12-24 | right |
| 36 | fly-io: shared-1x-1gb, shared-1x-256mb, shared-1x-512mb, shared-2x-2gb | feature.us_region | true | true | "\| iad \| Ashburn, Virginia (US) \|" | [page](https://docs.fly.io/reference/regions) | 2026-12-24 | right |
| 37 | fly-io: shared-1x-1gb, shared-1x-256mb, shared-1x-512mb, shared-2x-2gb | feature.websockets | unknown | true | "WebSockets work on Fly.io without extra configuration." | [page](https://docs.fly.io/networking/websockets) | 2026-12-24 | wrongly unknown |
| 38 | fly-io: shared-1x-1gb | limit.memory_gb | 1 GB | 1 GB | "with 1GB RAM \| $6.70/month \|" | [page](https://fly.io/docs/about/pricing/) | 2026-12-24 | right |
| 39 | fly-io: shared-1x-1gb | price.machine | $6.70 a month | $6.70 a month | "\| Started Machine, `shared-cpu-1x` with 1GB RAM \| $6.70/month \|" | [page](https://fly.io/docs/about/pricing/) | 2026-12-24 | right |
| 40 | fly-io: shared-1x-1gb | price.transfer | $0.02 per GB | $0.02 per GB | "\| Outbound data to the internet \| $0.02/GB in North America and Europe" | [page](https://fly.io/docs/about/pricing/) | 2026-12-24 | right |
| 41 | fly-io: shared-1x-256mb | limit.memory_gb | 0.25 GB | 256 MB | "`shared-cpu-1x` with 256MB RAM \| $2.19/month \|" | [page](https://fly.io/docs/about/pricing/) | 2026-12-24 | right |
| 42 | fly-io: shared-1x-256mb | price.machine | $2.19 a month | $2.19 a month | "\| Started Machine, `shared-cpu-1x` with 256MB RAM \| $2.19/month \|" | [page](https://fly.io/docs/about/pricing/) | 2026-12-24 | right |
| 43 | fly-io: shared-1x-256mb | price.transfer | $0.02 per GB | $0.02 per GB | "\| Outbound data to the internet \| $0.02/GB in North America and Europe" | [page](https://fly.io/docs/about/pricing/) | 2026-12-24 | right |
| 44 | fly-io: shared-1x-512mb | limit.memory_gb | 0.5 GB | 512 MB | "`shared-cpu-1x` with 512MB RAM \| $3.69/month \|" | [page](https://fly.io/docs/about/pricing/) | 2026-12-24 | right |
| 45 | fly-io: shared-1x-512mb | price.machine | $3.69 a month | $3.69 a month | "\| Started Machine, `shared-cpu-1x` with 512MB RAM \| $3.69/month \|" | [page](https://fly.io/docs/about/pricing/) | 2026-12-24 | right |
| 46 | fly-io: shared-1x-512mb | price.transfer | $0.02 per GB | $0.02 per GB | "\| Outbound data to the internet \| $0.02/GB in North America and Europe" | [page](https://fly.io/docs/about/pricing/) | 2026-12-24 | right |
| 47 | fly-io: shared-2x-2gb | limit.memory_gb | 2 GB | 2 GB | "with 2GB RAM \| $13.39/month \|" | [page](https://fly.io/docs/about/pricing/) | 2026-12-24 | right |
| 48 | fly-io: shared-2x-2gb | price.machine | $13.39 a month | $13.39 a month | "\| Started Machine, `shared-cpu-2x` with 2GB RAM \| $13.39/month \|" | [page](https://fly.io/docs/about/pricing/) | 2026-12-24 | right |
| 49 | fly-io: shared-2x-2gb | price.transfer | $0.02 per GB | $0.02 per GB | "\| Outbound data to the internet \| $0.02/GB in North America and Europe" | [page](https://fly.io/docs/about/pricing/) | 2026-12-24 | right |
| 50 | heroku: basic | feature.always_on | true | true | "\| Basic \| $7 \| 0.5 GB \| 1x-4x \| No \| Includes all Eco features; Free SSL; 10 process types; Always on;" | [page](https://www.heroku.com/pricing/) | 2026-12-24 | right |
| 51 | heroku: basic | feature.background_workers | true | true | "\| Basic \| $7 \| 0.5 GB \| 1x-4x \| No \| Includes all Eco features; Free SSL; 10 process types;" | [page](https://www.heroku.com/pricing/) | 2026-12-24 | right |
| 52 | heroku: basic, eco, performance-m, standard-2x | feature.docker | true | true | "Heroku Container Registry allows you to deploy your Docker images to Heroku." | [page](https://devcenter.heroku.com/articles/container-registry-and-runtime) | 2026-12-24 | right |
| 53 | heroku: basic, eco, performance-m, standard-2x | feature.eu_region | true | true | "eu Europe Common Runtime" | [page](https://devcenter.heroku.com/articles/regions) | 2026-12-24 | right |
| 54 | heroku: basic, eco, performance-m, standard-2x | feature.us_region | true | true | "us United States Common Runtime" | [page](https://devcenter.heroku.com/articles/regions) | 2026-12-24 | right |
| 55 | heroku: basic, eco, performance-m, standard-2x | feature.websockets | true | true | "For more details on the WebSocket protocol refer to RFC 6455, which is the version supported on Heroku." | [page](https://devcenter.heroku.com/articles/websockets) | 2026-12-24 | wrong |
| 56 | heroku: basic | limit.memory_gb | 0.5 GB | 0.5 GB | "\| Basic \| $7 \| 0.5 GB \|" | [page](https://www.heroku.com/pricing/) | 2026-12-24 | right |
| 57 | heroku: basic | limit.transfer_gb | 2000 GB | 2 TB | "Network bandwidth is soft limited at 2TB per app per month." | [page](https://devcenter.heroku.com/articles/limits) | 2026-12-24 | right |
| 58 | heroku: basic | past.transfer_gb | unknown | Not stated. Read: limits, pricing, dyno tiers and dyno scaling | "Network bandwidth is soft limited at 2TB per app per month." | [page](https://devcenter.heroku.com/articles/limits) | 2026-12-24 | right |
| 59 | heroku: basic | price.base | $7.00 a month | $7.00 a month | "\| Basic \| $7 \| 0.5 GB \|" | [page](https://www.heroku.com/pricing/) | 2026-12-24 | right |
| 60 | heroku: eco | feature.always_on | false | false | "Sleeps after 30 minutes of inactivity" | [page](https://www.heroku.com/pricing/) | 2026-12-24 | right |
| 61 | heroku: eco | feature.background_workers | true | false beside a web app; true for an app with only a worker | "In addition to the web dyno sleeping, if you have a worker Eco dyno, it also sleeps." | [page](https://devcenter.heroku.com/articles/eco-dyno-hours) | 2026-12-24 | wrong |
| 62 | heroku: eco | limit.active_hours | 1000 hours a month | 1000 hours a month | "The Eco dynos plan provides 1000 dyno hours for $5 per month." | [page](https://devcenter.heroku.com/articles/eco-dyno-hours) | 2026-12-24 | right |
| 63 | heroku: eco | limit.memory_gb | 0.5 GB | 0.5 GB | "\| Eco \| $5 \| 0.5 GB \|" | [page](https://www.heroku.com/pricing/) | 2026-12-24 | right |
| 64 | heroku: eco | limit.transfer_gb | 2000 GB | 2 TB | "Network bandwidth is soft limited at 2TB per app per month." | [page](https://devcenter.heroku.com/articles/limits) | 2026-12-24 | right |
| 65 | heroku: eco | past.active_hours | pause | pause | "all Eco dynos on your account are forced to sleep for the rest of the month" | [page](https://devcenter.heroku.com/articles/eco-dyno-hours) | 2026-12-24 | right |
| 66 | heroku: eco | past.transfer_gb | unknown | Not stated. Read: limits, pricing, dyno tiers and dyno scaling | "Network bandwidth is soft limited at 2TB per app per month." | [page](https://devcenter.heroku.com/articles/limits) | 2026-12-24 | right |
| 67 | heroku: eco | price.base | $5.00 a month | $5.00 a month | "\| Eco \| $5 \| 0.5 GB \|" | [page](https://www.heroku.com/pricing/) | 2026-12-24 | right |
| 68 | heroku: performance-m | feature.background_workers | true | true | "\| Performance-M \| $250 \| 2.5 GB \| 12x \| No \| Includes all Standard features;" | [page](https://www.heroku.com/pricing/) | 2026-12-24 | right |
| 69 | heroku: performance-m | limit.memory_gb | 2.5 GB | 2.5 GB | "\| Performance-M \| $250 \| 2.5 GB \|" | [page](https://www.heroku.com/pricing/) | 2026-12-24 | right |
| 70 | heroku: performance-m | limit.transfer_gb | 2000 GB | 2 TB | "Network bandwidth is soft limited at 2TB per app per month." | [page](https://devcenter.heroku.com/articles/limits) | 2026-12-24 | right |
| 71 | heroku: performance-m | past.transfer_gb | unknown | Not stated. Read: limits, pricing, dyno tiers and dyno scaling | "Network bandwidth is soft limited at 2TB per app per month." | [page](https://devcenter.heroku.com/articles/limits) | 2026-12-24 | right |
| 72 | heroku: performance-m | price.base | $250.00 a month | $250.00 a month | "\| Performance-M \| $250 \| 2.5 GB \|" | [page](https://www.heroku.com/pricing/) | 2026-12-24 | right |
| 73 | heroku: standard-2x | feature.always_on | true | true | "\| Standard-2X \| $50 \| 1 GB \| 2x-8x \| No \| Includes all Basic features;" | [page](https://www.heroku.com/pricing/) | 2026-12-24 | right |
| 74 | heroku: standard-2x | feature.background_workers | true | true | "\| Standard-2X \| $50 \| 1 GB \| 2x-8x \| No \| Includes all Basic features; Simple horizontal scalability; App metrics and threshold alerts; Preboot and zero-downtime deploys; Unlimited process types; Unlimited background workers;" | [page](https://www.heroku.com/pricing/) | 2026-12-24 | right |
| 75 | heroku: standard-2x | limit.memory_gb | 1 GB | 1 GB | "\| Standard-2X \| $50 \| 1 GB \|" | [page](https://www.heroku.com/pricing/) | 2026-12-24 | right |
| 76 | heroku: standard-2x | limit.transfer_gb | 2000 GB | 2 TB | "Network bandwidth is soft limited at 2TB per app per month." | [page](https://devcenter.heroku.com/articles/limits) | 2026-12-24 | right |
| 77 | heroku: standard-2x | past.transfer_gb | unknown | Not stated. Read: limits, pricing, dyno tiers and dyno scaling | "Network bandwidth is soft limited at 2TB per app per month." | [page](https://devcenter.heroku.com/articles/limits) | 2026-12-24 | right |
| 78 | heroku: standard-2x | price.base | $50.00 a month | $50.00 a month | "\| Standard-2X \| $50 \| 1 GB \|" | [page](https://www.heroku.com/pricing/) | 2026-12-24 | right |
| 79 | northflank: compute-100-2, compute-200, compute-50 | feature.docker | true | true | "ServicesBuild and deploy your code and custom Docker images" | [page](https://northflank.com/pricing) | 2026-12-24 | right |
| 80 | northflank: compute-100-2, compute-200, compute-50 | feature.eu_region | true | true | "\| Europe West \| `europe-west` \|" | [page](https://northflank.com/docs/v1/application/run/deploy-to-a-region) | 2026-12-24 | right |
| 81 | northflank: compute-100-2, compute-200, compute-50 | feature.persistent_disk | true | true | "Volumes can be added to your deployment services to persist data across restarts." | [page](https://northflank.com/docs/v1/application/databases-and-persistence/add-a-volume) | 2026-12-24 | right |
| 82 | northflank: compute-100-2, compute-200, compute-50 | feature.us_region | true | true | "\| US East1 \| `us-east1` \|" | [page](https://northflank.com/docs/v1/application/run/deploy-to-a-region) | 2026-12-24 | right |
| 83 | northflank: compute-100-2, compute-200, compute-50 | feature.websockets | true | true | "\| HTTP(S)/1.1 \| Common web servers, websockets \| Yes \|" | [page](https://northflank.com/docs/v1/application/network/configure-ports) | 2026-12-24 | right |
| 84 | northflank: compute-100-2 | limit.memory_gb | 2 GB | 2 GB | "\| 2 GB \| $0.03333 \| $24.00 \|" | [page](https://northflank.com/pricing) | 2026-12-24 | right |
| 85 | northflank: compute-100-2 | limit.vcpu | 1 vCPU | 1 vCPU | "\| 1 vCPU \| 2 GB \| $0.03333 \| $24.00 \|" | [page](https://northflank.com/pricing) | 2026-12-24 | right |
| 86 | northflank: compute-100-2 | price.base | $24.00 a month | $24.00 a month | "1 vCPU · 2 GB \| 1 vCPU \| 2 GB \| $0.03333 \| $24.00 \|" | [page](https://northflank.com/pricing) | 2026-12-24 | right |
| 87 | northflank: compute-100-2 | price.transfer | $0.06 per GB | $0.06 per GB | "Network egressIngress is free \| $0.06/ GB \|" | [page](https://northflank.com/pricing) | 2026-12-24 | right |
| 88 | northflank: compute-200 | limit.memory_gb | 4 GB | 4 GB | "\| 4 GB \| $0.06667 \| $48.00 \|" | [page](https://northflank.com/pricing) | 2026-12-24 | right |
| 89 | northflank: compute-200 | limit.vcpu | 2 vCPU | 2 vCPU | "\| 2 vCPU \| 4 GB \| $0.06667 \| $48.00 \|" | [page](https://northflank.com/pricing) | 2026-12-24 | right |
| 90 | northflank: compute-200 | price.base | $48.00 a month | $48.00 a month | "2 vCPU · 4 GB \| 2 vCPU \| 4 GB \| $0.06667 \| $48.00 \|" | [page](https://northflank.com/pricing) | 2026-12-24 | right |
| 91 | northflank: compute-200 | price.transfer | $0.06 per GB | $0.06 per GB | "Network egressIngress is free \| $0.06/ GB \|" | [page](https://northflank.com/pricing) | 2026-12-24 | right |
| 92 | northflank: compute-50 | limit.memory_gb | 1 GB | 1 GB | "\| 1 GB \| $0.01667 \| $12.00 \|" | [page](https://northflank.com/pricing) | 2026-12-24 | right |
| 93 | northflank: compute-50 | limit.vcpu | 0.5 vCPU | 0.5 vCPU | "\| 0.5 vCPU \| 1 GB \| $0.01667 \| $12.00 \|" | [page](https://northflank.com/pricing) | 2026-12-24 | right |
| 94 | northflank: compute-50 | price.base | $12.00 a month | $12.00 a month | "0.5 vCPU · 1 GB \| 0.5 vCPU \| 1 GB \| $0.01667 \| $12.00 \|" | [page](https://northflank.com/pricing) | 2026-12-24 | right |
| 95 | northflank: compute-50 | price.transfer | $0.06 per GB | $0.06 per GB | "Network egressIngress is free \| $0.06/ GB \|" | [page](https://northflank.com/pricing) | 2026-12-24 | right |
| 96 | railway: hobby, pro | feature.always_on | true | true | "Hobby and above run always-on." | [page](https://railway.com/pricing) | 2026-12-24 | right |
| 97 | railway: hobby, pro | feature.background_workers | true | true | "Services that are always running. Examples include web applications, backend APIs, message queues, database services, etc." | [page](https://docs.railway.com/services) | 2026-12-24 | right |
| 98 | railway: hobby, pro | feature.docker | true | true | "Use a Dockerfile to instruct Railway how to build a service." | [page](https://docs.railway.com/builds/dockerfiles) | 2026-12-24 | right |
| 99 | railway: hobby, pro | feature.eu_region | true | true | "\| EU West Metal \| Amsterdam, Netherlands \|" | [page](https://docs.railway.com/deployments/regions) | 2026-12-24 | right |
| 100 | railway: hobby, pro | feature.persistent_disk | true | true | "Volumes allow you to store persistent data for services on Railway." | [page](https://docs.railway.com/volumes) | 2026-12-24 | right |
| 101 | railway: hobby, pro | feature.us_region | true | true | "\| US East Metal \| Virginia, USA \|" | [page](https://docs.railway.com/deployments/regions) | 2026-12-24 | right |
| 102 | railway: hobby, pro | feature.websockets | true | true | "Support for websockets over HTTP/1.1." | [page](https://docs.railway.com/networking/public-networking/specs-and-limits) | 2026-12-24 | right |
| 103 | railway: hobby | limit.memory_gb | 8 GB | 8 GB | "Up to 5 replicas, at 8 vCPU / 8 GB RAM per replica" | [page](https://railway.com/pricing) | 2026-12-24 | right |
| 104 | railway: hobby | limit.vcpu | 8 vCPU | 8 vCPU | "Up to 5 replicas, at 8 vCPU / 8 GB RAM per replica" | [page](https://railway.com/pricing) | 2026-12-24 | right |
| 105 | railway: hobby | price.cpu | $20.00 per vCPU a month | $20.00 per vCPU a month | "\| CPU \| $20 / vCPU / month ($0.000463 / vCPU / minute) \|" | [page](https://docs.railway.com/pricing/plans) | 2026-12-24 | right |
| 106 | railway: hobby | price.memory | $10.00 per GB a month | $10.00 per GB a month | "\| RAM \| $10 / GB / month ($0.000231 / GB / minute) \|" | [page](https://docs.railway.com/pricing/plans) | 2026-12-24 | right |
| 107 | railway: hobby | price.subscription | $5.00 a month | $5.00 a month | "\| Hobby \| $5 / month \|" | [page](https://docs.railway.com/pricing/plans) | 2026-12-24 | right |
| 108 | railway: hobby | price.transfer | $0.05 per GB | $0.05 per GB | "\| Network Egress \| $0.05 / GB ($0.000000047683716 / KB) \|" | [page](https://docs.railway.com/pricing/plans) | 2026-12-24 | right |
| 109 | railway: pro | limit.memory_gb | 24 GB | 24 GB | "Up to 42 replicas, at 24 vCPU / 24 GB RAM per replica" | [page](https://railway.com/pricing) | 2026-12-24 | right |
| 110 | railway: pro | limit.vcpu | 24 vCPU | 24 vCPU | "Up to 42 replicas, at 24 vCPU / 24 GB RAM per replica" | [page](https://railway.com/pricing) | 2026-12-24 | right |
| 111 | railway: pro | price.cpu | $20.00 per vCPU a month | $20.00 per vCPU a month | "\| CPU \| $20 / vCPU / month ($0.000463 / vCPU / minute) \|" | [page](https://docs.railway.com/pricing/plans) | 2026-12-24 | right |
| 112 | railway: pro | price.memory | $10.00 per GB a month | $10.00 per GB a month | "\| RAM \| $10 / GB / month ($0.000231 / GB / minute) \|" | [page](https://docs.railway.com/pricing/plans) | 2026-12-24 | right |
| 113 | railway: pro | price.subscription | $20.00 a month | $20.00 a month | "\| Pro \| $20 / month \|" | [page](https://docs.railway.com/pricing/plans) | 2026-12-24 | right |
| 114 | railway: pro | price.transfer | $0.05 per GB | $0.05 per GB | "\| Network Egress \| $0.05 / GB ($0.000000047683716 / KB) \|" | [page](https://docs.railway.com/pricing/plans) | 2026-12-24 | right |
| 115 | render: 0.5c-512mb, 1c-2g, 2c-4g | feature.always_on | true | true | "To remove the Free instance limitations described below, you can upgrade your service to any paid compute plan." | [page](https://render.com/docs/free) | 2026-12-24 | wrong |
| 116 | render: 0.5c-512mb, 1c-2g, 2c-4g | feature.background_workers | true | true | "Background workers are services that run continuously (like a web service or a private service)" | [page](https://render.com/docs/background-workers) | 2026-12-24 | right |
| 117 | render: 0.5c-512mb, 1c-2g, 2c-4g, free | feature.docker | true | true | "Render fully supports Docker-based deploys." | [page](https://render.com/docs/docker) | 2026-12-24 | right |
| 118 | render: 0.5c-512mb, 1c-2g, 2c-4g, free | feature.eu_region | true | true | "Frankfurt, Germany" | [page](https://render.com/docs/regions) | 2026-12-24 | right |
| 119 | render: 0.5c-512mb, 1c-2g, 2c-4g | feature.persistent_disk | true | true | "You can attach a persistent disk to a paid Render web service, private service, or background worker." | [page](https://render.com/docs/disks) | 2026-12-24 | right |
| 120 | render: 0.5c-512mb, 1c-2g, 2c-4g, free | feature.us_region | true | true | "Oregon, USA" | [page](https://render.com/docs/regions) | 2026-12-24 | right |
| 121 | render: 0.5c-512mb, 1c-2g, 2c-4g, free | feature.websockets | true | true | "Render web services can accept inbound WebSocket connections from the public internet." | [page](https://render.com/docs/websocket) | 2026-12-24 | right |
| 122 | render: 0.5c-512mb | limit.memory_gb | 0.5 GB | 512 MB | "\| 512 MB RAM \| 0.5c-512mb \|" | [page](https://render.com/pricing.md) | 2026-12-24 | right |
| 123 | render: 0.5c-512mb | limit.transfer_gb | 5 GB | 5 GB | "\| Hobby \| 5 GB \|" | [page](https://render.com/docs/outbound-bandwidth) | 2026-12-24 | right |
| 124 | render: 0.5c-512mb | past.transfer_gb | pay_as_you_go | pay_as_you_go | "If you've linked a payment method, Render bills you for each additional GB of bandwidth" | [page](https://render.com/docs/outbound-bandwidth) | 2026-12-24 | right |
| 125 | render: 0.5c-512mb | price.base | $7.00 a month | $7.00 a month | "\| $7/month \| 512 MB RAM \| 0.5c-512mb \|" | [page](https://render.com/pricing.md) | 2026-12-24 | right |
| 126 | render: 0.5c-512mb | price.transfer | $0.15 per GB | $0.15 per GB | "$0.15 per GB for traffic sent over the public internet" | [page](https://render.com/docs/outbound-bandwidth) | 2026-12-24 | right |
| 127 | render: 1c-2g | limit.memory_gb | 2 GB | 2 GB | "\| 2 GB RAM \| 1c-2g \|" | [page](https://render.com/pricing.md) | 2026-12-24 | right |
| 128 | render: 1c-2g | limit.transfer_gb | 5 GB | 5 GB | "\| Hobby \| 5 GB \|" | [page](https://render.com/docs/outbound-bandwidth) | 2026-12-24 | right |
| 129 | render: 1c-2g | limit.vcpu | 1 vCPU | 1 vCPU | "\| 1 CPU \| $25/month \| 2 GB RAM \| 1c-2g \|" | [page](https://render.com/pricing.md) | 2026-12-24 | right |
| 130 | render: 1c-2g | past.transfer_gb | pay_as_you_go | pay_as_you_go | "If you've linked a payment method, Render bills you for each additional GB of bandwidth" | [page](https://render.com/docs/outbound-bandwidth) | 2026-12-24 | right |
| 131 | render: 1c-2g | price.base | $25.00 a month | $25.00 a month | "\| $25/month \| 2 GB RAM \| 1c-2g \|" | [page](https://render.com/pricing.md) | 2026-12-24 | right |
| 132 | render: 1c-2g | price.transfer | $0.15 per GB | $0.15 per GB | "$0.15 per GB for traffic sent over the public internet" | [page](https://render.com/docs/outbound-bandwidth) | 2026-12-24 | right |
| 133 | render: 2c-4g | limit.memory_gb | 4 GB | 4 GB | "\| 4 GB RAM \| 2c-4g \|" | [page](https://render.com/pricing.md) | 2026-12-24 | right |
| 134 | render: 2c-4g | limit.transfer_gb | 5 GB | 5 GB | "\| Hobby \| 5 GB \|" | [page](https://render.com/docs/outbound-bandwidth) | 2026-12-24 | right |
| 135 | render: 2c-4g | limit.vcpu | 2 vCPU | 2 vCPU | "\| 2 CPU \| $85/month \| 4 GB RAM \| 2c-4g \|" | [page](https://render.com/pricing.md) | 2026-12-24 | right |
| 136 | render: 2c-4g | past.transfer_gb | pay_as_you_go | pay_as_you_go | "If you've linked a payment method, Render bills you for each additional GB of bandwidth" | [page](https://render.com/docs/outbound-bandwidth) | 2026-12-24 | right |
| 137 | render: 2c-4g | price.base | $85.00 a month | $85.00 a month | "\| $85/month \| 4 GB RAM \| 2c-4g \|" | [page](https://render.com/pricing.md) | 2026-12-24 | right |
| 138 | render: 2c-4g | price.transfer | $0.15 per GB | $0.15 per GB | "$0.15 per GB for traffic sent over the public internet" | [page](https://render.com/docs/outbound-bandwidth) | 2026-12-24 | right |
| 139 | render: free | feature.always_on | false | false | "Render spins down a Free web service that goes 15 minutes without receiving any inbound traffic." | [page](https://render.com/docs/free) | 2026-12-24 | right |
| 140 | render: free | feature.persistent_disk | false | false | "Paid services can preserve local filesystem changes by attaching a persistent disk, but Free web services cannot." | [page](https://render.com/docs/free) | 2026-12-24 | right |
| 141 | render: free | first_paid_price | $7.00 a month | $7.00 a month | "\| $7/month \| 512 MB RAM \| 0.5c-512mb \|" | [page](https://render.com/pricing.md) | 2026-12-24 | right |
| 142 | render: free | limit.active_hours | 750 hours a month | 750 hours a month | "Render grants 750 Free instance hours to each workspace per calendar month" | [page](https://render.com/docs/free) | 2026-12-24 | right |
| 143 | render: free | limit.memory_gb | 0.5 GB | 512 MB | "\| 512 MB RAM \| free \|" | [page](https://render.com/pricing.md) | 2026-12-24 | right |
| 144 | render: free | limit.transfer_gb | 5 GB | 5 GB | "\| Hobby \| 5 GB \|" | [page](https://render.com/docs/outbound-bandwidth) | 2026-12-24 | right |
| 145 | render: free | past.active_hours | pause | pause | "Render suspends all of your Free web services until the start of the next month" | [page](https://render.com/docs/free) | 2026-12-24 | right |
| 146 | render: free | past.transfer_gb | pay_as_you_go | pay_as_you_go | "If you've linked a payment method, Render bills you for each additional GB of bandwidth" | [page](https://render.com/docs/outbound-bandwidth) | 2026-12-24 | right |
| 147 | render: free | price.base | $0.00 a month | $0.00 a month | "\| $0/month \| 512 MB RAM \| free \|" | [page](https://render.com/pricing.md) | 2026-12-24 | right |
| 148 | render: free | price.transfer | $0.15 per GB | $0.15 per GB | "$0.15 per GB for traffic sent over the public internet" | [page](https://render.com/docs/outbound-bandwidth) | 2026-12-24 | right |
