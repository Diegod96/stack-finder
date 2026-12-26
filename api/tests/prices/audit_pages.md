<!-- page: https://aiven.io/docs/products/postgresql/howto/prevent-full-disk -->
# Prevent PostgreSQL® full disk issues

To prevent this situation, Aiven automatically detects when your service is running out of free space and stops further write operations by setting the `default_transaction_read_only` parameter to `ON`.

<!-- page: https://aiven.io/docs/products/postgresql/howto/scale-disk-storage -->
# Scale disk storage for your Aiven for PostgreSQL® service

Adding or removing disk storage does not disrupt the running service. You pay only for extra storage instead of upgrading compute resources.

### Change storage on a running service[​](https://aiven.io/docs/products/postgresql/howto/scale-disk-storage#change-storage-on-a-running-service)

For example, if your service has a 80-GiB disk and you would like to add an extra 10-GiB disk, use:

<!-- page: https://aiven.io/pricing?product=pg -->
## PostgreSQL®

| PostgreSQL® | Free $0/month | Developer $5/month | Hobbyist starting from $12/month | Startup starting from $75/month | Business starting from $180/month | Premium starting from $270/month |
| --- | --- | --- | --- | --- | --- | --- |
| Restore to any point in time (PITR) | Single backup only for disaster recovery | Single backup only for disaster recovery | Single backup only for disaster recovery | 2 days | 14 days | 30 days |
| Dynamic disk sizing Add or remove additional storage to meet your growing business needs | Not available | Not available | Not available | Available at an additional cost | Available at an additional cost | Available at an additional cost |
| Total storage | 1 GB | 8 GB | 8 GB | 80 GB-11 TB | 80 GB-11 TB | 80 GB-11 TB |

<!-- page: https://www.cockroachlabs.com/pdf/Consumption_table_pricing.pdf -->
## Managed backups

Backup storage is billed per GiB-month for the backup data held in the month, at the rates in the tables below. The volume held depends on your backup frequency (5 minutes to 24 hours; default 1 hour) and retention (2 to 365 days; default 30 days). Backups are retained, and billed, for the retention period after a cluster is deleted.

## Rates by cloud and region

Compute in $/vCPU-hour; storage and backups in $/GiB-month. A dash means the edition is not offered in that region.

|Region|Mission Critical compute|Standard compute|Provisioned storage|Standard storage|Backup storage|
|---|---|---|---|---|---|
|N. Virginia (us-east-1)|$0.162|$0.092|$0.155|$0.32|$0.023|
|Ireland (eu-west-1)|$0.168|$0.099|$0.1705|$0.35|$0.023|

## Data transfer

Data transfer is billed per GiB on traffic leaving the cluster. Traffic into the cluster is free. Rates depend on where the traffic goes: within the same region, to another region, or to the internet. Internet egress rates decrease at higher monthly volumes.

To the internet, per GiB by monthly volume:

|Source region|First 10 TiB|Next 40 TiB|Next 100 TiB|Over 150 TiB|
|---|---|---|---|---|
|US, Canada, and Europe regions|$0.09216|$0.08704|$0.07168|$0.0512|

## Storage

**Standard storage.**Billed per GiB-month on the logicaldata you store. Three replicas are included in the rate.

<!-- page: https://www.cockroachlabs.com/pricing/ -->
# Priced with transparency

$0.092per vCPU-hour

= $67.16 per vCPU-month

<!-- page: https://docs.cockroachlabs.com/docs/continuum/cloud-api.md -->
# Use the CockroachDB Cloud API

### Create a Standard cluster

* The `usage_limits` field specifies the resource limits for the cluster. The `provisioned_virtual_cpus` field indicates the maximum number of virtual CPUs (vCPUs) the cluster can provision.

For example, to create a new Standard cluster named `notorious-moose` using the default values for the cloud provider and region:

  --json '{"name":"notorious-moose","provider":"GCP","plan":"STANDARD","spec":{"serverless":{"regions":["us-central1"],"usage_limits":{"provisioned_virtual_cpus":"2"}}}}'

<!-- page: https://docs.digitalocean.com/products/databases/postgresql/details/pricing/ -->
# PostgreSQL Pricing

Additional storage you add to a Standard Edition cluster costs $0.215 per GiB per month.

## Storage

You can add storage in 10 GiB increments up to the maximum for the plan, and you can enable storage autoscaling to add capacity automatically. For details, see How to Resize PostgreSQL Database Clusters.

<!-- page: https://www.digitalocean.com/pricing/managed-databases -->
### PostgreSQL Standard

| Memory | vCPUs | Disk | $/hr | $/mo |  |
| --- | --- | --- | --- | --- | --- |
| 1 GiB | 1 vCPU | Storage range: 10 GiB - 30 GiB. $0.215/GiB/mo, 10 GiB increments. | $0.02254 | $15.15 | Get Started |
| 4 GiB | 2 vCPUs | Storage range: 60 GiB - 120 GiB. $0.215/GiB/mo, 10 GiB increments. | $0.09063 | $60.90 | Get Started |

<!-- page: https://neon.com/pricing -->
# Neon Pricing Plans

> Neon is a complete set of cloud backend primitives built around Lakebase Postgres, for developers, startups, and agent platforms, from Databricks. Services include Lakebase Postgres, Managed Better Auth, a Data API, Functions, Object Storage, and an AI Gateway, on three plans: Free, Launch, and Scale. Lakebase Postgres on Neon includes autoscaling, instant restore, and scale-to-zero, and works with any language, framework, or ORM that supports Postgres. Storage is unlimited on paid plans and grows with your usage. Pay only for what you use on paid plans; no monthly minimum and no per-project fee. The Free plan includes 100 projects (see How much does a database per tenant or per agent cost?).

<!-- page: https://planetscale.com/compare/aurora-vs-planetscale -->
## When Aurora is the better fit

- **Your load drops to zero.** Aurora Serverless can scale down to 0 ACUs, but only when there are no client connections, and not with RDS Proxy or Global Database. Resuming takes about 15 seconds. PlanetScale clusters don't scale to zero, though Postgres starts at $5/mo single-node and $15/mo HA.

<!-- page: https://render.com/articles/do-render-apps-sleep-or-have-cold-starts -->
## Background workers, cron jobs, and Postgres

| Service type | Spin-down behavior (per docs) | Free plan available |
| --- | --- | --- |
| Render Postgres | No idle spin-down. Note other limitations, including 1 GB of storage and a 30-day expiration. | Yes |
| [Background workers](https://render.com/docs/background-workers) | Run continuously and receive no incoming network traffic | No |

## Short answer

Only web services on the Free compute plan spin down after inactivity. Paid compute plans do *not* spin down.

<!-- page: https://render.com/docs/free -->
### Upgrading to a paid instance

To remove the Free instance limitations described below, you can upgrade your service to any paid compute plan. See Changing a service's compute plan.

### Spinning down on idle

Render **spins down** a Free web service that goes 15 minutes without receiving any inbound traffic. This includes both HTTP requests and WebSocket messages from existing connections.

### 30-day limit

**Free Render Postgres databases expire 30 days after creation.** An expired Free database is inaccessible unless you upgrade it to a paid compute plan.

After a Free database expires, you have a grace period of 14 days to upgrade it to a paid compute plan. After the grace period, Render **deletes** the database (along with all of its data).

## Create a Free instance

   - Other service types don't support Free instances.

<!-- page: https://render.com/docs/compute-plans -->
#### Web service plans

| CPU | RAM | Plan ID | Legacy Plan Name |
| --- | --- | --- | --- |
| 0.1 CPU | 512 MB | **`free`** |  |
| 0.5 CPU | 512 MB | **`0.5c-512mb`** | **`starter`** |

#### Render Postgres plans

| CPU | RAM | Plan ID | Legacy Plan Name |
| --- | --- | --- | --- |
| 0.1 CPU | 256 MB | **`free`** |  |
| 0.1 CPU | 256 MB | **`0.1c-256mb`** | **`basic-256mb`** |

<!-- page: https://render.com/docs/postgresql-creating-connecting -->
## Create your database

   - You can specify 1 GB or any multiple of 5 GB.

### Running out of storage

**If your database exceeds its storage limit, it becomes unhealthy.** Render automatically suspends the database to prevent data loss or other unexpected behavior.

<!-- page: https://render.com/pricing.md -->
### Postgres

- Expandable storage ($0.30/GB)

<!-- page: https://supabase.com/docs/guides/database/extensions/pgvector -->
### Enable the extension

3. Search for "vector" and enable the extension.

<!-- page: https://supabase.com/docs/guides/platform/billing-faq -->
### How is the Fair Use Policy applied?

If your organization is restricted for exceeding its Storage size, egress, or cached egress quota, you can still list and delete objects and buckets through the Storage API and S3 protocol. Downloads, uploads, and requests to other services return a 402 status code. Storage size is averaged over the billing cycle, so deleting objects lowers it gradually. For more information, see Delete objects and Manage Storage size usage.

### What is a grace period and does it reset after usage drops?

When your organization exceeds plan limits, you receive a grace period before fair use policy applies. After this grace period ends, the dashboard will continue to show a notice indicating that your grace period is over, even if you have dropped back under plan limits. This is a warning that serves as an indicator that your organization previously exceeded usage limits.

### What will happen when I exceed the Free Plan quota?

You will be notified when you exceed the Free Plan quota. It is important to take action at this point. If you continue to exceed the limits, service restrictions will apply. To avoid service restrictions, you can [manage your usage](https://supabase.com/docs/guides/platform/manage-your-usage) or upgrade to a paid plan. Learn more about restrictions in the [Fair Use Policy](https://supabase.com/docs/guides/platform/billing-faq#fair-use-policy) section.

<!-- page: https://docs.digitalocean.com/products/app-platform/details/pricing/ -->
## Current Plans

| API/CLI Slug | CPUs | RAM | Bandwidth Allowance | Price | Manual Scaling | Auto Scaling |
|---|---|---|---|---|---|---|
| `apps-s-1vcpu-0.5gb` | 1 shared | 512 MiB | 50 GiB per month | $5.00 per month | No | No |
| `apps-s-1vcpu-1gb-fixed` | 1 shared | 1 GiB | 100 GiB per month | $10.00 per month | No | No |
| `apps-s-1vcpu-2gb` | 1 shared | 2 GiB | 200 GiB per month | $25.00 per month | Yes | No |
| `apps-s-2vcpu-4gb` | 2 shared | 4 GiB | 250 GiB per month | $50.00 per month | Yes | No |

## Bandwidth

Each App Platform plan includes an amount of free outbound data transfer. Additional outbound transfer is billed at $0.02 per GiB. Inbound transfer to App Platform is free.

<!-- page: https://docs.digitalocean.com/products/app-platform/how-to/scale-to-zero/ -->
# How to Configure Scale to Zero in App Platform (private)

To request access, contact Support, your account team, or your Customer Success team.

## How to Configure Scale to Zero

You can configure inactivity sleep (Scale to Zero) in a service’s app spec as shown in the following example:

<!-- page: https://docs.fly.io/networking/websockets -->
# WebSockets

WebSockets work on Fly.io without extra configuration. An app with an [`[http_service]`](https://docs.fly.io/reference/configuration#the-http_service-section) section accepts `ws://` and `wss://` connections, and Fly Proxy passes the upgraded connection through to your app.

<!-- page: https://docs.fly.io/launch/scale-machine -->
## Check the VM resources on an app

These Machines are running at the `shared-cpu-1x` preset scale, with a single shared vCPU and 256MB RAM.

### Select a preset CPU/RAM combination

Scaled VM Type to 'shared-cpu-2x'
      CPU Cores: 2

<!-- page: https://docs.fly.io/about/free-plan -->
## How the Free plan works

- **With a credit card:** you get **$5 of usage every month**.

The Free plan is for your personal organization, the one we create when you sign up. It doesn’t expire.

## When the $5 runs out

We email you when you have $1 or less of the month’s $5 left. When you use up the $5, your organization moves to Developer automatically, so nothing stops. The month’s $5 is removed, and the whole month’s usage is billed at standard rates from the first cent, not just the usage above $5. The Free plan limits are lifted. If you stay on the Free plan, you get a new $5 on the 1st.

## Free plan limits

- **Machines:** up to 3, with no performance Machines.

`fly deploy` creates 2 Machines per app by default. Use `fly deploy --ha=false` to run 1 Machine per app, so you can run up to 3 apps.

<!-- page: https://devcenter.heroku.com/articles/websockets -->
## Table of Contents [expand]

For more details on the WebSocket protocol refer to RFC 6455, which is the version supported on Heroku.

<!-- page: https://devcenter.heroku.com/articles/eco-dyno-hours -->
## Dyno Sleeping

If an app has an Eco web dyno, and that dyno receives no web traffic in a 30-minute period, it **sleeps**. In addition to the web dyno sleeping, if you have a worker Eco dyno, it also sleeps.

Apps that only use an Eco worker dyno don’t sleep, because they don’t respond to web requests. Be mindful of this as they may run 24/7 and consume from your pool of hours.

## Plan Info

The Eco dynos plan provides 1000 dyno hours for $5 per month. This dyno hours pool is shared by all Eco dynos in your account.

<!-- page: https://www.heroku.com/pricing/ -->
## Containers Heroku Dynos

| Dyno Type | Price / Month | RAM | Compute | Requires Private Space | More Details |
| --- | --- | --- | --- | --- | --- |
| Basic | $7 | 0.5 GB | 1x-4x | No | Includes all Eco features; Free SSL; 10 process types; Always on; 0.28 Dyno Units / Month |
| Standard-2X | $50 | 1 GB | 2x-8x | No | Includes all Basic features; Simple horizontal scalability; App metrics and threshold alerts; Preboot and zero-downtime deploys; Unlimited process types; Unlimited background workers; Can combine with Performance dynos; 2 Dyno Units / Month |
| Performance-M | $250 | 2.5 GB | 12x | No | Includes all Standard features; Predictable performance for your highest traffic applications; Dedicated compute resources; Autoscaling; Can mix with Standard dynos; 8 Dyno Units / Month |

<!-- page: https://northflank.com/blog/vercel-backend-limitations -->
### 1. Cold starts and function timeouts

Now, with Northflank, your code runs in a container that stays up. It’s already running when a request comes in, so there’s nothing to spin up. You’re not limited by a fixed timeout. And even if your handler takes a few minutes, that’s fine. It just keeps going.

<!-- page: https://www.digitalocean.com/compute -->
## Frequently asked questions

A Droplet is a long-running server that you configure and manage. A MicroVM is a lightweight virtual machine with its own isolated kernel that pauses automatically when idle, keeps its memory, files, and running processes, and resumes where it left off on the next request. Compute is billed only while a MicroVM is running. Choose Droplets for always-on workloads. Choose MicroVMs for bursty or intermittent work that needs an isolated environment per session, such as sandboxes for untrusted code and per-user environments.

<!-- page: https://docs.digitalocean.com/products/marketplace/catalog/docker/ -->
# Docker

This 1-click enables you to create a DigitalOcean droplet pre-installed with recommended Docker tools (docker-engine, docker-compose).

<!-- page: https://www.digitalocean.com/pricing/droplets -->
### Basic Droplets

| Memory | vCPU | Transfer | SSD | $/hr | $/mo |
| --- | --- | --- | --- | --- | --- |
| 1 GiB | 1 vCPU | 1,000 GiB | 25 GiB | $0.00893 | $6.00 |

## Droplets specific questions

By default, each Droplet you create comes with its own public IPv4 address. You can also assign Floating IPs to your Droplets for high availability. For Bundled Plans, a public IPv4 is included at no extra cost. Public IPv4 addresses for Droplets with v5 configurations are billed separately from the v5 configuration and appear as their own line item on your invoice. The introductory line-item price is currently $0.00/hour, but is subject to change in accordance with the DigitalOcean Terms of Service. You can also create a Private Droplet, which isn't assigned a public IP address, so there's no IPv4 line item on your bill. This is a good fit for workloads that don't need to be reachable from the public internet, which keeps them more secure.

<!-- page: https://docs.digitalocean.com/support/how-do-i-fix-disk-space-issues-on-my-droplet/ -->
# How do I fix disk space issues on my Droplet?

When the space on the Droplet’s disk is full, it can interfere with the Droplet’s functionality, such as causing database write issues, being unable to view application logs, Droplet resizing problems, and being unable to reset the Droplet’s root password. Clearing space on the Droplet’s hard disk allows the Droplet to function normally.

<!-- page: https://docs.digitalocean.com/products/droplets/details/pricing/ -->
## Bandwidth Billing

Each Droplet plan includes an amount of free outbound data transfer. Additional outbound transfer is billed at $0.01 per GiB. Inbound transfer to Droplets is free.

<!-- page: https://docs.hetzner.com/cloud/apps/list/docker-ce -->
# Docker CE

This app contains a ready to use Docker installation. You can install it via the Hetzner Console or the Hetzner Cloud API.

<!-- page: https://www.hetzner.com/cloud/regular-performance -->
## CPX02

eu-central FSN1 NBG1

eu-central HEL1

ap-southeast SIN

Cloud servers located in the EU include at least 20 TB of included traffic. For each additional TB at EU-Central locations we charge € 1.00 per hour, excl. VAT.

## CPX12

eu-central FSN1 NBG1

eu-central HEL1

ap-southeast SIN

Cloud servers located in the EU include at least 20 TB of included traffic. For each additional TB at EU-Central locations we charge € 1.00 per hour, excl. VAT.

## CPX22

eu-central NBG1

eu-central HEL1

ap-southeast SIN

Cloud servers located in the EU include at least 20 TB of included traffic. For each additional TB at EU-Central locations we charge € 1.00 per hour, excl. VAT.

<!-- page: https://docs.hetzner.com/cloud/servers/faq/ -->
## How can I increase the primary disk of my cloud server?

Cloud servers primary disks are bound to their respective plan. In order to increase the primary disk, you have to `Rescale` the server.

<!-- page: https://docs.aws.amazon.com/lightsail/latest/userguide/understanding-snapshots-in-amazon-lightsail.html -->
## Automatic snapshots

If you're hosting critical information on your Lightsail instance or block storage disk, you should back them up often by creating manual snapshots. However, it's not always easy to find the time to perform frequent administrative tasks. If that's the case for you, then use automatic snapshots to have Lightsail create daily backups of your instance or block storage disk on your behalf, without manual interaction. The latest seven daily automatic snapshots are stored before the oldest one is replaced with the newest one.

# Snapshots in Amazon Lightsail

You can create point-in-time snapshots of instances, databases, and block storage disks in Amazon Lightsail, and use them as baselines to create new resources or for data backup. A snapshot contains all of the data that is needed to restore your resource (from the moment when the snapshot was taken). When you restore a resource by creating it from a snapshot, the new resource begins as an exact replica of the original resource that was used to create the snapshot. You will be billed a [snapshot storage fee](https://aws.amazon.com/lightsail/pricing/) for snapshots on your Lightsail account; whether they are manual snapshots, automatic snapshots, copied snapshots, or system disk snapshots. If you experience data corruption or a disk failure, you can create a disk from a snapshot that you have taken and replace the old disk. You can also use snapshots to provision new disks and attach them during a new instance launch.

<!-- page: https://aws.amazon.com/blogs/compute/building-a-pocket-platform-as-a-service-with-amazon-lightsail/ -->
#### *Setting up your Lightsail instance*

4. After you connect to the instance, install Docker to help manage deployment and configuration:

<!-- page: https://repost.aws/knowledge-center/lightsail-instance-failed-status-check -->
### Instance status check failure

If the root device is full and the file system reached capacity, then the instance might enter into emergency mode. To resolve this issue, increase your Lightsail plan or bundle your plan with one that has a larger volume size.

<!-- page: https://techdocs.akamai.com/quick-deploy-apps/docs/docker -->
# Docker

Deploy Docker, a tool that enables you to create, deploy, and manage containers. Each container is a lightweight standalone package containing the code, libraries, runtime, system settings, and dependencies required to run an application, deployed with its own CPU, memory, block I/O, and network resources.

### Base distribution and plan

- **Recommended plans:** All plan types and sizes can be used.

<!-- page: https://api.linode.com/v4/network-transfer/prices -->
{"data": [{"id": "distributed_network_transfer", "label": "Distributed Network Transfer", "price": {"hourly": 0.01, "monthly": null}, "region_prices": [], "transfer": 0}, {"id": "network_transfer", "label": "Network Transfer", "price": {"hourly": 0.005, "monthly": null}, "region_prices": [{"id": "id-cgk", "hourly": 0.015, "monthly": null}, {"id": "br-gru", "hourly": 0.007, "monthly": null}], "transfer": 0}], "page": 1, "pages": 1, "results": 2}

<!-- page: https://techdocs.akamai.com/cloud-computing/docs/network-transfer-usage-and-costs -->
# Usage costs

Any transfer usage that exceeds your monthly allotment is billed based on the service region (see the [Pricing page](https://www.akamai.com/cloud/pricing)). If no transfer is included, all transfer is billed. Transfer usage is charged at the end of the billing period.

<!-- page: https://techdocs.akamai.com/linode-api/reference/get-linode-transfer.md -->
# OpenAPI definition

                    "billable": {
                      "description": "__Read-only__ The amount of network transfer this Linode has used, in GB, past your monthly quota.",
                    "quota": {
                      "description": "__Read-only__ The amount of network transfer this Linode adds to your transfer pool, in GB, for the current month's billing cycle.",

<!-- page: https://techdocs.akamai.com/cloud-computing/docs/understanding-how-billing-works -->
## GB vs GiB conversion of bytes

Akamai uses two different standards of bytes conversion, depending on the billed product. Most Akamai products, including CDN and NetStorage, use the base-10 (decimal) conversion. This means: 1 GB = 1,000,000,000 bytes (1 billion bytes). Certain compute services (Object Storage, Block Storage, and compute network transfer) use the base-2 (binary) conversion, where 1 GB is 230 bytes. While often referred to colloquially as gigabytes, these are technically **gibibytes (GiB)**, as defined by the International Electrotechnical Commission (IEC). Similarly, 1 TB is 240 bytes i.e. 1024 GBs. When products are using the base-2 conversion of bytes, you may encounter the terms GB and GiB used interchangeably, but always assume the calculation is based on the binary powers of 2.

<!-- page: https://techdocs.akamai.com/cloud-computing/docs/manage-disks-on-a-compute-instance -->
## Add additional storage

The local storage capacity of a Linode can only be increased by upgrading to a larger plan. This lets you increase the size of existing disks or add additional disks. [Block Storage](https://techdocs.akamai.com/docs/block-storage) volumes can also be used to add additional storage, though these volumes are separate from a Linode's local disks and, for some use cases, may be less performant.

<!-- page: https://docs.vultr.com/how-to-use-vultrs-docker-marketplace-application -->
Docker is a platform for developing, shipping, and running applications in isolated containers. Containers package an application with its dependencies, ensuring consistent behavior across different environments. Docker simplifies deployment, scaling, and management of applications through lightweight, portable containers. The Vultr Docker Marketplace Application deploys Docker Community Edition (CE) with a pre-configured environment, enabling you to begin deploying containers immediately.

<!-- page: https://docs.vultr.com/support/products/compute/instances/how-do-i-recover-access-to-a-vultr-instance-that-is-at-100-disk-usage -->
If you’re unable to log in to your Vultr instance even after using the web console the issue may be caused by 100% disk usage. When disk space is full, services may fail to start, login sessions can be blocked, and even plan resizing may not succeed until space is freed.

<!-- page: https://aiven.io/blog/new-developer-tier-for-aiven-for-postgres -->
### Do I get to choose where the service runs?

As with the Free tier, you can choose the geographical area (Asia Pacific, Australia, Europe or North America), but not the cloud provider or region. If that’s a requirement, the selection is available in the Professional level plans.

<!-- page: https://aiven.io/docs/platform/reference/list_of_clouds -->
## DigitalOcean[​](https://aiven.io/docs/platform/reference/list_of_clouds#digitalocean)

| north america | do-nyc | United States, New York: New York |
| europe | do-fra | Europe, Germany: Frankfurt |

<!-- page: https://aiven.io/pricing.md -->
## Published plan rates

Smallest plan per tier, in USD, in DigitalOcean, New York (do-nyc). Free, Developer, and Hobbyist columns show monthly prices; other columns show hourly prices. All paid plans are billed by the hour.

### Startup

- 1 node, on any supported cloud and region.

<!-- page: https://www.cockroachlabs.com/blog/embedded-durable-execution-dbos-cockroachdb/ -->
### 1. **Disable** `LISTEN/NOTIFY`![Copy Icon](https://www.cockroachlabs.com/images/icons/copy-icon.svg)

PostgreSQL’s `LISTEN/NOTIFY` mechanism is used by DBOS to wake up waiting workflows without polling. CockroachDB does not implement this mechanism, so it must be disabled explicitly; DBOS falls back to polling automatically:

<!-- page: https://docs.digitalocean.com/products/databases/postgresql/details/availability/ -->
# PostgreSQL Availability

| PostgreSQL Machine Type | NYC1 | NYC2 | NYC3 | AMS3 | SFO2 | SFO3 | SGP1 | LON1 | FRA1 | TOR1 | BLR1 | SYD1 | ATL1 | RIC1 | MKC1 | MEM1 |
| Shared CPU | ✓ | ✓ | ✓ | ✓ | ◐ Premium AMD CPUs are not available. | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ◐ Only Premium CPUs are available. | ◐ Only Premium Intel CPUs are available. | ◐ Only Premium Intel CPUs are available. | ◐ Only AMDv5 CPUs are available. |

The table shows which machine types are available in each region. Not every plan size is available in every region, and availability can also depend on current capacity. To confirm that a specific edition and plan size is available, check the plan selector on the [**Create Database Cluster** page](https://cloud.digitalocean.com/databases/new?utm_source=docs-agent&utm_medium=md).

<!-- page: https://neon.com/docs/introduction/scale-to-zero.md -->
# Scale to Zero

Neon compute scales to zero after an _inactive_ period of 5 minutes. For Neon Free plan users, this setting is fixed. Paid plan users can disable the scale-to-zero setting to maintain an always-active compute.

<!-- page: https://planetscale.com/docs/plans/regions -->
### AWS regions

- AWS eu-west-1 (Dublin) — `eu-west`
- AWS us-east-1 (Northern Virginia) — `us-east`

### Azure regions

- Azure westeurope (Netherlands) — `azure-westeurope`

<!-- page: https://planetscale.com/pricing.md?region=eu-west -->
### Postgres EBS non-HA (single node)

| SKU     | Architecture | vCPU | Memory  | Monthly price (USD) |
| ------- | ------------ | ---- | ------- | ------------------- |
| PS-5    | arm64        | 1/16 | 512 MiB | $5                  |
| PS-10   | arm64        | 1/8  | 1 GiB   | $13                 |
| PS-20   | arm64        | 1/4  | 2 GiB   | $19                 |
| PS-40   | arm64        | 1/2  | 4 GiB   | $31                 |

# PlanetScale pricing

Prices on this page based on AWS eu-west-1 (Dublin)

<!-- page: https://api.planetscale.com/www/storage-rates?region=eu-west -->
{"rate":"0.138"}

<!-- page: https://api.planetscale.com/www/egress-rates?region=eu-west -->
{"rate":"0.06"}

<!-- page: https://supabase.com/docs/guides/platform/free-project-pausing -->
# Project Pausing

Projects under a paid plan cannot be paused and are not subject to automatic pausing for inactivity. To pause a project currently under a paid plan, first transfer the project to an organization on the Free plan.

<!-- page: https://docs.digitalocean.com/developer-center/deploy-an-app-using-websockets-to-app-platform/ -->
## Step 8: Validate the App's Deployment

Now that you have deployed a websocket based app, you'll want to validate not only that the app is running but also that it accepts and handles websocket connections.

This repository was archived by the owner on Apr 28, 2025. It is now read-only.

<!-- page: https://fly.io/docs/about/pricing/ -->
## Everything we bill for

Prices are in USD. Machine prices in this table are for Ashburn, Virginia (`iad`) and Secaucus, NJ (`ewr`), our lowest-priced regions. Machine prices vary by region; see [Started Fly Machines](https://docs.fly.io/about/pricing#started-fly-machines) for the full list. Monthly Machine prices assume 30 days of continuous runtime. Machines are billed by the second while they’re running, so an always-on Machine costs slightly more in a 31-day month.
| Started Machine, `shared-cpu-1x` with 512MB RAM | $3.69/month |  |
| Started Machine, `shared-cpu-2x` with 2GB RAM | $13.39/month |  |

### An app running in three regions

| One `shared-cpu-1x` 1GB Machine in Frankfurt (`fra`) | $7.73 |

<!-- page: https://docs.fly.io/launch/autostop-autostart -->
## Configure autostop/autostart

  - If `"off"`, Fly Proxy will never stop Machines. If `"stop"`, Fly Proxy stops Machines when the app has excess capacity. If `"suspend"`, Fly Proxy suspends Machines (if possible) when the app has excess capacity. Starting a Machine from a `suspended` state is faster than starting a Machine from a `stopped` state, but there are [some caveats](https://community.fly.io/t/autosuspend-is-here-machine-suspension-is-enabled-everywhere/20942) that you should know about.

## Scale to zero

Scale to zero is autostop/autostart with no Machines kept running. With these settings in `fly.toml`, Fly Proxy stops all of your app’s Machines when there’s no traffic and starts one again when a request arrives. They’re what `fly launch` writes by default. Set `internal_port` to the port your app listens on.

<!-- page: https://docs.fly.io/reference/regions -->
## Fly.io Regions

| fra | Frankfurt, Germany | ✓ | ✓ |
| iad | Ashburn, Virginia (US) | ✓ | ✓ |

<!-- page: https://fly.io/pricing.md -->
### Machines — compute

| Preset | Per hour | Per month |
| --- | --- | --- |
| shared-cpu-2x · 512MB | $0.0061 | $4.39 |

### Machines — compute by region

| Region | Code | Multiplier | shared-cpu-1x · 256MB | performance-1x · 2GB |
| --- | --- | --- | --- | --- |
| Frankfurt, Germany | fra | 1.154 | $2.53 | $38.08 |

# Fly.io pricing

Prices in USD, excluding tax. Compute prices are for Ashburn (iad); other

<!-- page: https://devcenter.heroku.com/articles/container-registry-and-runtime -->
### Unsupported Dockerfile Commands

- `VOLUME` - Volume mounting is not supported. The [filesystem of the dyno is ephemeral](https://devcenter.heroku.com/articles/dynos#ephemeral-filesystem).

<!-- page: https://northflank.com/docs/v1/application/use-cases/run-background-tasks -->
# Run background tasks

Run work outside a request to your web application. Choose a service for a continuous worker or a job for a task that ends.

<!-- page: https://api.northflank.com/v1/plans -->
{"data":{"plans":[{"id":"nf-compute-20","name":"nf-compute-20","type":["deployment"],"currency":"usd","cpuResource":0.2,"ramResource":512,"configuration":{"type":"northflank","resources":{"cpu":{"resources":{"limit":0.2}},"memory":{"resources":{"limit":512}}}},"amountPerHour":0.008,"amountPerMonth":5.4},{"id":"nf-compute-10","name":"nf-compute-10","type":["deployment"],"currency":"usd","cpuResource":0.1,"ramResource":256,"configuration":{"type":"northflank","resources":{"cpu":{"resources":{"limit":0.1}},"memory":{"resources":{"limit":256}}}},"amountPerHour":0.004,"amountPerMonth":2.7}]}}

<!-- page: https://api.aiven.io/v1/service_types -->
{"service_types":{"pg":{"service_plans":[{"service_type":"pg","service_plan":"hobbyist","regions":{"do-fra":{"disk_space_mb":8192,"price_usd":"0.016","node_cpu_count":1,"node_memory_mb":1024},"do-nyc":{"disk_space_mb":8192,"price_usd":"0.016","node_cpu_count":1,"node_memory_mb":1024}}},{"service_type":"pg","service_plan":"startup-4","regions":{"do-fra":{"disk_space_mb":81920,"price_usd":"0.103","node_cpu_count":2,"node_memory_mb":4096,"disk_space_step_mb":10240,"disk_space_cap_mb":409600,"disk_space_gb_price_usd":"0.00054"},"do-nyc":{"disk_space_mb":81920,"price_usd":"0.103","node_cpu_count":2,"node_memory_mb":4096,"disk_space_step_mb":10240,"disk_space_cap_mb":409600,"disk_space_gb_price_usd":"0.00054"}}}]}}}

<!-- page: https://api.vultr.com/v2/plans -->
{"plans":[{"id":"vc2-1c-0.5gb","vcpu_count":1,"ram":512,"disk":10,"disk_type":"SSD","disk_count":1,"bandwidth":512,"monthly_cost":3.5,"hourly_cost":0.005,"monthly_cost_preemptible":3.5,"hourly_cost_preemptible":0.005,"invoice_type":"monthly","type":"vc2","locations":["ewr"],"cpu_vendor":"Intel","storage_type":"local_storage","vcpu_type":"thread","deploy_ondemand":true,"deploy_preemptible":false,"location_cost":{},"gpu_brand":"none"},{"id":"vc2-1c-1gb","vcpu_count":1,"ram":1024,"disk":25,"disk_type":"SSD","disk_count":1,"bandwidth":1024,"monthly_cost":5},{"id":"vc2-1c-2gb","vcpu_count":1,"ram":2048,"disk":55,"disk_type":"SSD","disk_count":1,"bandwidth":2048,"monthly_cost":10},{"id":"vc2-2c-4gb","vcpu_count":2,"ram":4096,"disk":80,"disk_type":"SSD","disk_count":1,"bandwidth":3072,"monthly_cost":20,"hourly_cost":0.027,"monthly_cost_preemptible":20,"hourly_cost_preemptible":0.027,"invoice_type":"monthly","type":"vc2","locations":["ewr","ord"],"cpu_vendor":"Intel","storage_type":"local_storage","vcpu_type":"thread","deploy_ondemand":true,"deploy_preemptible":false,"location_cost":{"sao":{"monthly_cost":30,"hourly_cost":0.041,"monthly_cost_preemptible":30,"hourly_cost_preemptible":0.041}},"gpu_brand":"none"},{"id":"vc2-1c-1gb","vcpu_count":1,"ram":1024,"disk":25,"disk_type":"SSD","disk_count":1,"bandwidth":1024,"monthly_cost":5,"hourly_cost":0.007,"monthly_cost_preemptible":5,"hourly_cost_preemptible":0.007,"invoice_type":"monthly","type":"vc2","locations":["ewr","ord","dfw","sea","lax","atl","ams","lhr","fra","sjc","syd","yto","cdg","nrt","waw","mad","icn","mia","sgp","sto","mex","sao","mel","bom","jnb","tlv","blr","del","scl","itm","man"],"cpu_vendor":"Intel","storage_type":"local_storage","vcpu_type":"thread","deploy_ondemand":true,"deploy_preemptible":false,"location_cost":{"sao":{"monthly_cost":7.5,"hourly_cost":0.01,"monthly_cost_preemptible":7.5,"hourly_cost_preemptible":0.01}},"gpu_brand":"none"},{"id":"vc2-2c-4gb","vcpu_count":2,"ram":4096,"disk":80,"disk_type":"SSD","disk_count":1,"bandwidth":3072,"monthly_cost":20,"hourly_cost":0.027,"monthly_cost_preemptible":20,"hourly_cost_preemptible":0.027,"invoice_type":"monthly","type":"vc2","locations":["ewr","ord","dfw","sea","lax","atl","ams","lhr","fra","sjc","syd","yto","cdg","nrt","waw","mad","icn","mia","sgp","sto","mex","sao","mel","bom","jnb","tlv","blr","del","scl","itm","man"],"cpu_vendor":"Intel","storage_type":"local_storage","vcpu_type":"thread","deploy_ondemand":true,"deploy_preemptible":false,"location_cost":{"sao":{"monthly_cost":30,"hourly_cost":0.041,"monthly_cost_preemptible":30,"hourly_cost_preemptible":0.041}},"gpu_brand":"none"}]}

<!-- page: https://docs.vultr.com/support/platform/billing/how-are-bandwidth-caps-calculated -->
Your bandwidth cap is the total of your free bandwidth, instance bandwidth, and any purchased bandwidth. For billing purposes, each month has **672 hours**, with the exception of GPU servers and Vultr VX1™ Cloud Compute, which are billed in **730-hour** months. Bandwidth allocations are made hourly throughout the month.

* **Free Bandwidth**: Each month you receive a **2 TB** allotment of free bandwidth. There is **no carryover** of unused free bandwidth between months.

* **Instance Bandwidth**: Instance bandwidth is allocated each hour the instance is running. Each instance plan has a different monthly cap, so each hour the instance runs, you accrue one hour's worth of that instance's monthly cap.

<!-- page: https://docs.cockroachlabs.com/docs/continuum/faq.md -->
### How does Continuum Cloud relate to CockroachDB and CockroachDB Cloud?

Continuum Cloud is built on CockroachDB. Every cluster on Continuum Cloud is a CockroachDB cluster, and CockroachDB documentation applies to SQL and database behavior on every Continuum Cloud cluster. Continuum Cloud is enabled per organization: new CockroachDB Cloud organizations use Continuum Cloud, and the same user can belong to Continuum Cloud and other Cloud organizations.

### Which cloud providers and regions does each edition support?

| Cloud | Region | Standard | Mission Critical |
| - | - | - | - |
| AWS | N. Virginia (us-east-1) | ✓ | ✓ |
| AWS | Ireland (eu-west-1) | ✓ | ✓ |

<!-- page: https://www.cockroachlabs.com/docs/stable/postgresql-compatibility -->
### Advisory locks

In a cluster that is upgrading to v26.3, the advisory lock functions return an error until the upgrade is finalized. Session-scoped advisory locks are not supported. The session-scoped functions fall into two groups:

<!-- page: https://www.cockroachlabs.com/docs/stable/vector -->
`VECTOR` functionality is compatible with the [`pgvector`](https://github.com/pgvector/pgvector) extension for PostgreSQL.

<!-- page: https://docs.hetzner.com/robot/general/traffic/ -->
# Traffic

## Traffic

All root servers have a dedicated 1 GBit uplink by default and with it unlimited traffic. Inclusive monthly traffic for servers with 10Gbit uplink is 20TB. There is no bandwidth limitation. We will charge € 1 ($1.20)/TB for overusage.

For some cloud products and colocation products, there are different amounts of included traffic. See below.

| Resource Name | Traffic[1](https://docs.hetzner.com/robot/general/traffic/#fn-1) |
| --- | --- |
| CPX Cloud Server | 20 TB for EU 0.5-5 TB for SIN locations, depending on plan 1-5 TB for US locations, depending on plan |

## Exceeding traffic for cloud servers, cloud load balancers, dedicated root servers with a 10 Gbit uplink, and colocation racks

If customers go over the traffic limit, then we charge them for the additional traffic in blocks of 100 MB. That is equal to 0.0001 TB.

<!-- page: https://planetscale.com/pricing.md?region=azure-westeurope -->
### Postgres EBS non-HA (single node)

| SKU     | Architecture | vCPU | Memory  | Monthly price (USD) |
| ------- | ------------ | ---- | ------- | ------------------- |
| PS-10   | x86-64       | 1/8  | 1 GiB   | $12                 |

# PlanetScale pricing

Prices on this page based on Azure westeurope (Netherlands)

<!-- page: https://api.planetscale.com/www/storage-rates?region=azure-westeurope -->
{"rate":"0.148"}

<!-- page: https://api.planetscale.com/www/egress-rates?region=azure-westeurope -->
{"rate":"0.06"}

<!-- page: https://raw.githubusercontent.com/vultr/govultr/master/account_test.go -->
					"instance_bandwidth_credits": 1,
					"free_bandwidth_credits": 2048,
					"purchased_bandwidth_credits": 0,

<!-- page: https://aiven.io/docs/products/postgresql/reference/pg-connection-limits -->
## `max_connections` defaults[​](https://aiven.io/docs/products/postgresql/reference/pg-connection-limits#max_connections-defaults)

| Plan | Max connections |
| --- | --- |
| Developer | 15 |
| Free | 20 |
| Hobbyist | 25 |
| Startup/Business/Premium-4 | 100 |

## Reserved connections[​](https://aiven.io/docs/products/postgresql/reference/pg-connection-limits#reserved-connections)

Every Aiven for PostgreSQL service reserves three connections for superuser access, which Aiven uses to manage the service. Depending on the PostgreSQL version and the service, Aiven reserves three more connections for monitoring, for a total of six.

# Connection limits per plan for Aiven for PostgreSQL®

## Reserved connections[​](https://aiven.io/docs/products/postgresql/reference/pg-connection-limits#reserved-connections)

Reserved connections guarantee that Aiven always has capacity available. Service management can also use non-reserved connections. Monitoring can use them too, up to a fixed connection limit that it never goes over. The remaining capacity is therefore an upper limit, not a guarantee for your applications.

When you size [connection pools](https://aiven.io/docs/products/postgresql/howto/manage-pool), subtract six from `max_connections`. This keeps the combined pool size within the limit on any service.

<!-- page: https://www.vultr.com/resources/faq/ -->
The $2.50 IPv6 only sandbox plan is intended for general platform testing and it is limited to 2 instances per account. The $3.50 plan is similar to the $2.50 plan but it also includes an IPv4 address by default. The limit on the $3.50 plan is 5 instances per account. Their primary purpose is for early development and testing of ideas before upgrading or snapshot re-deployment to a larger permanent instance. These plans are not available for API automation.

<!-- page: https://api.vultr.com/v2/regions -->
{"regions":[{"id":"ewr","city":"New Jersey","country":"US","continent":"North America"},{"id":"fra","city":"Frankfurt","country":"DE"}]}

<!-- page: https://aiven.io/docs/platform/concepts/service-pricing -->
#### Aiven for PostgreSQL and Aiven for MySQL[​](https://aiven.io/docs/platform/concepts/service-pricing#aiven-for-postgresql-and-aiven-for-mysql)

- A single node
- 1 CPU per virtual machine
- 1 GB RAM
- up to 8 GB disk storage
- Monitoring for metrics and logs
- Backups
- For PostgreSQL: `max_connections` limit set to `20`

# Service pricing

## Service plans[​](https://aiven.io/docs/platform/concepts/service-pricing#service-plans)

### Developer tier[​](https://aiven.io/docs/platform/concepts/service-pricing#developer-tier)

Developer tier plans, pricing, and limits vary by product. Developer tier services are not automatically powered off when inactive.

<!-- page: https://docs.digitalocean.com/platform/regional-availability/ -->
### Paperspace Datacenters

- ✓ **Full availability**. The product is offered in this datacenter. For GPU and Spot GPU plans, this does not guarantee current capacity. Contract plans require a contract.

<!-- page: https://planetscale.com/docs/postgres/pricing -->
### Example monthly bill for a small SaaS app

- **$5 for [disk](https://planetscale.com/docs/postgres/pricing#storage-pricing)** covers 40 GB beyond the included 10 GB (40 GB × $0.125/GB).

## Overview

- Usage beyond the included defaults is charged based on the costs for that resource, this includes:

  - Network egress beyond the included amount

<!-- page: https://planetscale.com/pricing.md -->
### Postgres EBS non-HA (single node)

| PS-10   | arm64        | 1/8  | 1 GiB   | $10                 |
| PS-20   | arm64        | 1/4  | 2 GiB   | $17                 |
| PS-40   | arm64        | 1/2  | 4 GiB   | $28                 |
| PS-5    | arm64        | 1/16 | 512 MiB | $5                  |

# PlanetScale pricing

Prices on this page based on AWS us-east-1 (N. Virginia)

<!-- page: https://www.postgresql.org/docs/current/explicit-locking.html -->
### 13.3.5. Advisory Locks

There are two ways to acquire an advisory lock in PostgreSQL: at session level or at transaction level. Once acquired at session level, an advisory lock is held until explicitly released or the session ends. Unlike standard lock requests, session-level advisory lock requests do not honor transaction semantics: a lock acquired during a transaction that is later rolled back will still be held following the rollback, and likewise an unlock is effective even if the calling transaction fails later. A lock can be acquired multiple times by its owning process; for each completed lock request there must be a corresponding unlock request before the lock is actually released. Transaction-level lock requests, on the other hand, behave more like regular lock requests: they are automatically released at the end of the transaction, and there is no explicit unlock operation. This behavior is often more convenient than the session-level behavior for short-term usage of an advisory lock. Session-level and transaction-level lock requests for the same advisory lock identifier will block each other in the expected way. If a session already holds a given advisory lock, additional requests by it will always succeed, even if other sessions are awaiting the lock; this statement is true regardless of whether the existing lock hold and new request are at session level or transaction level.

<!-- page: https://aiven.io/blog/claimable-postgresql-for-ai-agents -->
## Can I use a claimable database in production?

- Open source based, with no lock-in. Aiven runs unmodified open source PostgreSQL. Standard tools, extensions such as pgvector, and pg_dump all work the way you expect, in and out.

<!-- page: https://aiven.io/docs/products/postgresql/concepts/pg-connection-pooling -->
## Connection pooling benefits[​](https://aiven.io/docs/products/postgresql/concepts/pg-connection-pooling#connection-pooling-benefits)

Without a connection pooler, the database connections are handled directly by PostgreSQL backend processes, with one process per connection:

# Aiven for PostgreSQL® connection pooling with PgBouncer

Connection pooling requires a startup plan or higher.

<!-- page: https://www.postgresql.org/docs/current/sql-listen.html -->
## Description

`LISTEN` registers the current session as a listener on the notification channel named *`channel`*. If the current session is already registered as a listener for this notification channel, nothing is done.

<!-- page: https://neon.com/docs/introduction/regions.md -->
## AWS regions

- AWS Europe (Frankfurt): `aws-eu-central-1`

## Product availability

You can create a project in any region listed above, but not every backend product is available in every region yet. Postgres and Managed Better Auth run in all regions. Object Storage, Functions, the AI Gateway, and [Realtime](https://neon.com/docs/realtime/overview) are rolling out region by region.

<!-- page: https://render.com/docs/regions -->
## Deploy your apps and datastores close to your users.

- Frankfurt, Germany

You can deploy Render services to any of the following regions to minimize latency for your users:

<!-- page: https://supabase.com/pricing -->
### Pro

- 8 GB disk size per project

  then $0.125 per GB

## Frequently asked questions

Yes. Spend caps are on by default on the Pro Plan. You can turn spend caps off for usage beyond the Plan limits to pay as you grow.

<!-- page: https://supabase.com/docs/guides/platform/regions -->
## General regions

- Europe `Central EU (Frankfurt)`

# Available regions

Each Supabase project is deployed to one primary region. Choose the location closest to your users for the best performance.

<!-- page: https://devcenter.heroku.com/articles/dyno-scaling-and-process-limits -->
### Cedar Scaling Limits

- Apps running on [Eco](https://devcenter.heroku.com/articles/dyno-tiers#eco-tier) or [Basic](https://devcenter.heroku.com/articles/dyno-tiers#basic-tier) dynos can have only one dyno running per process type.

<!-- page: https://devcenter.heroku.com/articles/procfile -->
## Procfile format

- `<process type>` is an alphanumeric name for your command, such as `web`, `worker`, `urgentworker`, `clock`, and so on.

<!-- page: https://devcenter.heroku.com/articles/dyno-types -->
## Dynos in Cedar

We limit access to Performance dynos to customers with an established payment history. Private and Shield dynos are only available with [Cedar](https://devcenter.heroku.com/articles/generations#cedar)-generation [Private Spaces](https://devcenter.heroku.com/articles/private-spaces) and [Shield Spaces](https://devcenter.heroku.com/articles/shield-private-space).

<!-- page: https://devcenter.heroku.com/articles/regions -->
## Viewing available regions

eu         Europe                   Common Runtime

<!-- page: https://devcenter.heroku.com/articles/dyno-runtime -->
## Common Runtime

The Common Runtime runs and manages dynos in a single multi-tenant network per region. Two [regions](https://devcenter.heroku.com/articles/regions) are available, US and EU. Each dyno is secured with strong firewall rules so even though all dynos run in a single, flat network, they are strongly isolated from each other. See the certifications for this runtime in the table [here](https://www.heroku.com/compliance).

## Choosing a Dyno Runtime For Your App

The runtime for an app is set at creation time. The Common Runtime is the default.

<!-- page: https://northflank.com/docs/v1/application/run/deploy-to-a-region -->
# Deploy to a region

| Europe West | `europe-west` | EMEA |

You can deploy your code to a specific region by [creating a project](https://northflank.com/docs/v1/application/getting-started/create-a-project) in that region. This allows jobs or services to be run closer to customers, your development team, or external service for better connectivity.

<!-- page: https://docs.railway.com/deployments/regions -->
## [Region options](https://docs.railway.com/deployments/regions#region-options)

| EU West Metal | Amsterdam, Netherlands | `europe-west4-drams3a` |

<!-- page: https://railway.com/pricing -->
## Say goodbye to overprovisioning and optimizing box sizes. Railway [only charges you for what your app uses](https://blog.railway.com/p/why-usage-based-pricing-is-honest).

- 7-Day Log History
- Global regions

[Deploy with Hobby](https://railway.com/new)

- 30-Day Log History
- Concurrent global regions

[Deploy with Pro](https://railway.com/new)

<!-- page: https://render.com/docs/background-workers -->
## Offload asynchronous tasks to a separate service listening on a queue.

**Background workers** are services that run continuously (like a [web service](https://render.com/docs/web-services) or a [private service](https://render.com/docs/private-services)), but they don't receive any incoming network traffic. Instead, these services usually poll a task queue (such as one backed by a [Render Key Value](https://render.com/docs/key-value) instance) and process new tasks as they come in:

<!-- page: https://docs.aws.amazon.com/lightsail/latest/userguide/understanding-regions-and-availability-zones-in-amazon-lightsail.html -->
## Regions for Lightsail

+ EU (Frankfurt) (eu-central-1)

Lightsail is available in the following Regions.

<!-- page: https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-faq-data-transfer-allowance.html -->
## How does my data transfer allowance for instances vary by AWS Region?

The regional data transfer allowance for Lightsail instances is found on [Amazon Lightsail pricing](https://aws.amazon.com/lightsail/pricing/). The allowance is the same for all AWS Regions, with the exception of the Asia Pacific (Mumbai & Sydney & Jakarta & Malaysia & Hong Kong) and South America (São Paulo) Regions. Plans in the Mumbai, Sydney, Jakarta, Malaysia, Hong Kong and São Paulo Regions include half the data transfer allowances of other Regions.

<!-- page: https://api.linode.com/v4/regions/eu-central/availability -->
[{"region": "eu-central", "plan": "g6-nanode-1", "available": true}]

<!-- page: https://api.linode.com/v4/linode/types -->
[{"id": "g6-nanode-1", "label": "Nanode 1GB"}, {"id": "g6-standard-2", "label": "Linode 4GB"}]

<!-- page: https://api.linode.com/v4/regions -->
[{"id": "eu-central", "label": "Frankfurt, DE"}, {"id": "us-east", "label": "Newark, NJ"}]

<!-- page: https://api.linode.com/v4/regions/us-east/availability -->
[{"region": "us-east", "plan": "g6-standard-2", "available": true}]

<!-- page: https://docs.digitalocean.com/products/databases/postgresql/how-to/create/ -->
# How to Create PostgreSQL Database Clusters

## How to Create a Database Cluster Using the DigitalOcean CLI

   The following example creates a PostgreSQL cluster named `example-database` in the `nyc1` region with a single 1 GB node:

# How to Create PostgreSQL Database Clusters

## How to Create a Database Cluster Using the DigitalOcean CLI

   doctl databases create example-database --engine pg --version 18 --region nyc1 --size db-s-1vcpu-1gb --num-nodes 1

<!-- page: https://aiven.io/docs/products/postgresql/concepts/pg-free-tier -->
# Aiven for PostgreSQL® free tier

## Features and limitations[​](https://aiven.io/docs/products/postgresql/concepts/pg-free-tier#features-and-limitations)

- Power off free services with no continuative activity on the service. A notification is sent before the service is powered off. You can power them back on at any time.

<!-- page: https://aiven.io/sla -->
# Aiven Service Level Agreement

Aiven will provide the Cloud Services with a Monthly Uptime Percentage of at least 99.99% during a calendar month ("**Service Level Objective**" or "**SLO**"). In the event Aiven does not meet the SLO, the Customer will be eligible to receive Service Credits as described below. This Aiven Service Level Agreement ("**SLA**") states the Customer’s sole and exclusive remedy for any failure by Aiven to meet the SLO.

# Aiven Service Level Agreement

## Definitions

"**Downtime**" means a period of time when the Cloud Services have no external connectivity.

# Aiven Service Level Agreement

## Service Credits

If the Downtime is caused by a failure in Aiven's software or operations, the Cloud Services of Startup, Business and Premium levels are provided with the Service Credits covering thirty (30) times the amount of the Downtime Period that exceeds the amount of the Downtime Period allowed by the SLO. The amount of the Service Credits provided to the Customer for Downtime Periods having taken place during a calendar month may not exceed in aggregate the value of the fees charged from the Customer for the same Cloud Services during the three (3) preceding calendar months.

# Aiven Service Level Agreement

## Exemptions

The Downtime caused by the following events shall not be taken into account when calculating the Monthly Uptime Percentage:

3. Periodic Maintenance Updates, which shall not occur more often than once (1) per calendar month;
4. Critical Bug fixes and Security Updates;

<!-- page: https://docs.digitalocean.com/reference/terraform/reference/resources/database_cluster/ -->
# digitalocean_database_cluster

## Create a new database cluster based on a backup of an existing cluster.

```hcl
resource "digitalocean_database_cluster" "doby" {
  name       = "dobydb"
  engine     = "pg"
  version    = "15"
  size       = "db-s-1vcpu-2gb"
  region     = "nyc1"
  node_count = 1
  tags       = ["production"]
}
```

<!-- page: https://docs.digitalocean.com/products/databases/postgresql/reference/api/ -->
# PostgreSQL API Reference

### cURL

```bash
curl -X POST \
  -d '{"name": "backend", "engine": "pg", "version": "14", "region": "nyc3", "size": "db-s-2vcpu-4gb", "num_nodes": 2, "storage_size_mib": 61440, "tags": ["production"], "do_settings": {"service_cnames": ["db.example.com", "database.myapp.io"]}}' \
  "https://api.digitalocean.com/v2/databases"
```

<!-- page: https://www.vultr.com/api/ -->
# Account

## Get Account Bandwidth Info

### Response samples

    - "free_bandwidth_credits": 2048,

<!-- page: https://www.akamai.com/cloud/pricing/cpu -->
# CPU Plans and Pricing

## Shared CPU plans

| Plan | $/Mo | $/Hr | RAM | CPUs | Storage | Transfer | Network In/Out |  |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Linode 192 GB | $1,152.00 | $1.7280 | 192 GB | 32 | 3840 GB | 20 TB | 40/12 Gbps | [Sign up](https://login.linode.com/signup) |

Egress overage costs = US$0.005 per GB
