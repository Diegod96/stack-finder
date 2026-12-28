# Stack Finder

Find the right software, tools and tech stack for your project.

Give it a public GitHub link, a live site or a description. It works out what the project needs, compares real plans using checked vendor facts, and recommends one, with the runner-up and what would change the answer.

It covers databases, app hosting, servers, logins, payments, email and AI models.

To see it work, open the page and press **Open the demo**: a recorded run of a real public project. It needs no keys and makes no AI calls.

Status: it works on real projects, on a private site. In a blind test on seven projects it had never seen, 97.5% of its facts and 5 of 7 picks were right: [how accurate it is](docs/accuracy.md).

## Run it

You need Docker, [uv](https://docs.astral.sh/uv/), Node 22 and pnpm.

```
make check   # set up and run every check
make api     # then, in another terminal:
make web
make ports   # where to open it
```

Every project and run belongs to a member, and signing in is not finished: the API checks it, but the page does not have it yet. Until then the API refuses every request from the page, the demo's too.

The two bundled reports can be served alone, with no sign-in, database or keys. Run this in place of `make api`, with the API's port from `make ports`:

```
cd api && uv run uvicorn stack_finder.demo:app --port 30000
```

## Run it in containers

This is optional and only for this machine. It builds two Linux images: the API, and the page reader with its own Chromium.

```
make up      # build, migrate, start and wait until both are ready
make web     # the page, in another terminal
make down    # stop both, keep the database
make clean   # delete this checkout's database, containers and images
```

- The API is on `127.0.0.1`, on the same port as `make api`, so stop that one first. The page reader has no port. Only the API can call it, with a password made for each `make up`.
- The containers get no keys, so the AI and Firecrawl's paid service stay off.
- `make up` prints the command that runs the price job there.
- `API_MEMORY=1g READER_MEMORY=3g make up` changes the memory limits. The defaults are 512 MB and 1.5 GB.
- Chrome keeps its sandbox. That needs `docker/reader/chromium-seccomp.json`, which is Docker's own default filter plus `chroot`, `clone`, `setns` and `unshare`.
- `docker/reader/Dockerfile` takes Chromium from Debian as it was on one day. Move `DEBIAN_DAY` and `CHROMIUM` on to get security fixes.

`make bench ARGS="native docker --out /a/folder/outside/git"` times the containers against this Mac. `bench/run.py` says how. Run one at a time, with nothing else heavy going on.

## Hosting

**Do not deploy this version.** Signing in is not finished. The API refuses anything that does not prove itself, and the page and `cloud/` do not do that yet.

The page is on Vercel, the API and page reader are on Cloudflare Containers, and the database is on Neon. All of it is private.

```
(cd cloud && npx wrangler@4.177.0 deploy)   # the API and the page reader. Needs Docker and Node 22.19 or later
(cd web && vercel deploy --prod)            # the page
```

- Every Vercel address needs a sign-in to the Vercel account. The page adds `API_TOKEN` to its calls, and Cloudflare refuses calls without it.
- The page reader has no address of its own. Only the API can reach it.
- Both containers sleep when nobody uses them. The first request after that takes longer.
- Cloudflare runs the price job every day at 10:15 UTC. `npx wrangler@4.177.0 tail` and the dashboard show its log. Plans it holds keep their old price until someone decides: `cd api && DATABASE_URL=... uv run stack-finder prices held`, then `approve` or `reject`.
- `cloud/src/index.js` allows 20 runs a day. Each run also has its own AI spending limit.
- Cloudflare's secrets are `DATABASE_URL` (Neon's direct address, not the pooled one), `API_TOKEN` and `READER_TOKEN`. `ANTHROPIC_API_KEY` is optional. Vercel's are `API_URL` and the same `API_TOKEN`.
- The API also needs these, and refuses every request while one is missing: `API_INTERNAL_TOKEN` (what Cloudflare proves itself with, never the same as `API_TOKEN`), `CLERK_SECRET_KEY`, `CLERK_JWT_KEY` (the public key, as PEM), `CLERK_ISSUER`, `CLERK_AUDIENCE` (`stack-finder`, which Clerk must be told to put in its session tokens) and `APP_ORIGIN` (the page's address, such as `https://example.com`). `STACK_FINDER_BUILD_ID` names the build.
- A deploy reaches the containers once they have gone to sleep, so it can take a few minutes.

## License

The code is under the [MIT license](LICENSE). Vendor logos and quoted text belong to their owners.
