# Stack Finder

Find the right software, tools and tech stack for your project.

Give it a public GitHub link, a live site or a description. It works out what the project needs, compares real plans using checked vendor facts, and recommends one, with the runner-up and what would change the answer.

It covers databases, app hosting, servers, logins, payments, email and AI models.

To see it work, sign in and press **Open the demo**: a recorded run of a real public project. It makes no AI calls.

Status: it works on real projects, for its members only. In a blind test on seven projects it had never seen, 97.5% of its facts and 5 of 7 picks were right: [how accurate it is](docs/accuracy.md).

## Run it

You need Docker, [uv](https://docs.astral.sh/uv/), Node 22 and pnpm.

```
make check   # set up and run every check
make preview # the page with made-up people, offline, to look at in a browser
```

`make api`, `make web` and `make ports` run the API and the page alone and say where. Every project and run belongs to a member, and both refuse everyone until sign-in is set up: a Clerk application, the settings under "Hosting", a ledger and a member. Without them `make web` answers everything but `/sign-in` with 503, the demo too. The page proves itself to the API with `API_TOKEN` and the API expects `API_INTERNAL_TOKEN`, which Cloudflare swaps when hosted.

The API can serve the two bundled reports alone, with no sign-in, database or keys:

```
cd api && uv run uvicorn stack_finder.demo:app --port 30000
curl http://127.0.0.1:30000/api/reports/demo
```

### Try signing in, offline

`make check-layers` builds the page and runs it with the Worker's code, the API and a database of its own, over real HTTP. Made-up members sign in with keys that are made for that one run. Clerk, web pages and AI are stand-ins, so it calls nobody and costs nothing. It needs `make setup` once, and is part of `make check`. `cloud/test/layers.test.mjs` is the test, and `api/tests/serve.py` says how to run that API by hand.

`make preview` runs the same three layers to look at in a browser, and needs `make setup` once too. It prints an address for a report of A and one of B, and takes lines such as `b`, `out`, `revoke` and `down` to switch person, sign out, end access or stop the API. `lose` loses the answer to the next start after it was saved, and `calls` counts what was asked, started and paid for. `delete a` deletes A for good, with the real command. `wait 5` delays each check of the sign-in by five seconds. The browser gets no sign-in and is kept on this machine.

### What an error means

| Status | Who says it | What it means |
|---|---|---|
| 401, 403, 404, 413, 415, 422, 429 | any layer, the same everywhere | the request was refused. Trying it again unchanged does not help, except after a wait for 429 |
| 400 | any layer | the address cannot be read, or a start has no valid key |
| 409 | the Worker or the API | the key of this start was already used to ask for something else |
| 502 | the page or the Worker | what came back from the next layer was not an answer from Stack Finder: nothing, a crash, a redirect or a web page |
| 503 | the page | its sign-in settings are missing or wrong |
| 503 | the Worker | it is closed, or the API is asleep. Only a visit of `PILOT_SUBJECT` wakes it (see "Hosting"). These have the header `x-no-capacity`, and the page asks nothing more until Resume. The one exception is a start, which says when to try again: while the page is seen, it does that by itself, at most four times in a row |
| 503 | the API | It has no ledger of deletions, or one that does not match the database: see "Delete a member" |
| 503 | the API | Clerk cannot say whether the session is active, too many calls are waiting, or starting a run took too long. Both proxies pass it on |

After a 502 or 503 to a start, the run may exist. The Worker looks for it, and it goes on only if the API had accepted it.

The page gives each start a key. Asking again with the same key and the same request finds the run that it began, and never begins a second one, not even when the day's runs are used up. The database keeps the key for as long as the run. The page forgets it on a reload. If the first try took one of the day's runs but left no run, asking again stays 503: only a new start can begin one.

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
- `make up` prints the command that runs the price job there. That job now needs a ledger of deletions (see "Delete a member"), which the containers do not have, so it refuses.
- `API_MEMORY=1g READER_MEMORY=3g make up` changes the memory limits. The defaults are 512 MB and 1.5 GB.
- Chrome keeps its sandbox. That needs `docker/reader/chromium-seccomp.json`, which is Docker's own default filter plus `chroot`, `clone`, `setns` and `unshare`.
- `docker/reader/Dockerfile` takes Chromium from Debian as it was on one day. Move `DEBIAN_DAY` and `CHROMIUM` on to get security fixes.

`make bench ARGS="native docker --out /a/folder/outside/git"` times the containers against this Mac. `bench/run.py` says how. Run one at a time, with nothing else heavy going on.

## Add a member

Only at the command line. Both commands need `DATABASE_URL` and `DELETION_LEDGER`, and take what they need on standard input, not as arguments. A database that has never had a member needs `stack-finder deletion new` first.

```
stack-finder members add < who                  # {"issuer": …, "subject": …}, prints the owner id
stack-finder members claim-old < claim          # {"owner_id": …, "proof": …, "approved_by": …}, only counts
stack-finder members claim-old --apply < claim  # gives them what was saved before anything had an owner
```

**A claim can never be changed or taken back.** Before `--apply`, check that the owner id is the right person's, and read the counts of the run without it.

**The first time, on a database from before owners:** stop the old API and its daily job, then run `stack-finder migrate`. It gives up after waiting 10 seconds for something else that uses the database, and changes nothing. After it, never run the old version on that database again: it knows nothing of owners or of who was deleted. To go back, keep the Worker shut and keep this code.

## Delete a member

Only at the command line, by an operator, never through the page or the API. The API can go on meanwhile. It has two settings:

- `DELETION_LEDGER`: a private file (mode 600) outside the database that lists every deletion. The API reads it before it shows, resumes or pays for anything, and answers 503 without it. Never put it in the same backup as the database. Always use the newest copy. The API and the command must use the same file on the same machine, and both must be able to make files beside it: one for each member while something is paid for them. Without that nothing is paid for.
- `DELETION_DATABASE_URL`: a database role for this only. `deletion grants NAME` prints what it needs. It never falls back to `DATABASE_URL`. The first run makes tables of its own, so give the rights again after it. Until then the command says what is missing and changes nothing.

```
stack-finder deletion new              # once, for a database that has no members yet
stack-finder deletion delete < who     # counts what there is, and gives a code
stack-finder deletion delete < who     # with that code, deletes it
stack-finder deletion replay < head    # in a restored backup
```

`who` is a private file with `{"owner_id": …, "issuer": …, "subject": …, "code": …}`. All three must be one and the same member. They are not taken as arguments, because other programs can see those.

- It keeps them out first, and that stays, whatever happens next. Then it deletes run by run. What was already asked of the AI is let finish, so its cost is known.
- A paid request of theirs that is just leaving this machine is let go first. Once they are kept out, no new one begins. This also holds when the API has lost its connection to the database, but only on one machine. "Leaving" ends when the system has taken the last byte. What the AI's provider does with it is not known here.
- **They are not kept out from the moment the command starts.** Mostly it takes milliseconds, but there is no upper limit: it waits up to 30 seconds for each thing that is in the way, and may then give up. Look at the answer.
- Start it in the database that is in use. It can only be finished there: another copy may not know all that was spent.
- What stays is a row with a random id and a hash, and what their calls cost by day and model, without anyone's id. Rows from before anything had an owner are counted and left alone.
- Keep the `head` of the last answer. It is how `replay` knows an old copy of the ledger.

| Exit code | What it means | What to do |
|---|---|---|
| 0 | Done. Doing it again changes nothing | Keep the `head` |
| 1 | Refused. This command changed nothing. An earlier one still counts | Read why |
| 2 | Only counted | Look at the counts, and run it again with the code |
| 3 | Not finished. `kept_out` says whether they are out by now | Run the same command again |
| 4 | They are out, but some reports may be someone else's, so nothing was deleted | See below |

After 3 or 4, `kept_out` is one of these:

- `yes`: they are out, and that stays. Part of their data may still be there. `seconds_until_kept_out` is there if this command did it, counted from its start.
- `no`: nothing has changed. **They can still sign in**, and what runs for them goes on.
- `unknown`: it was cut off while this was being saved. Until you run it again, the API may refuse everyone.

If the command was killed and said nothing, it is unknown too. Run it again.

**Code 4** is about reports from before anything had an owner. They name one of the member's runs, but not everywhere, or name another project. The first answer counts them as `disputed_reports`. Nobody can open them, and nothing of the member is deleted while they are there. Others are not affected, and can be deleted too. A person must find out whose they are, with proof from outside the database. If they are the member's, delete just those reports by hand and run the command again. If not, or if nobody can tell, leave them: the member stays kept out and their data stays closed. No command decides this. `replay` says the same about a backup that still has them, before it changes anything.

**To restore a backup**, restore it to a separate database, run `migrate`, then `replay`, and only then point the API at it. Until `replay` is done, the API, unfinished runs and the daily job all refuse to work there.

`replay` also sets both monthly AI limits to 0 when the ledger does not know the database yet, and says so as `month_limits_set_to_zero`. A backup does not know what was spent after it was made. Compare with the AI provider's bill, then set them again by hand:

```sql
update month_limits set limit_usd = 4 where bucket = 'research';
update month_limits set limit_usd = 3 where bucket = 'prices';
```

Before that, either wait for the next UTC month, or take what was already spent this month and is not in the database off the 4 and the 3 (not below 0), and set the usual values again next month. Compare call by call, as equal totals prove nothing: a call that was only set aside in the backup counts there in full, but may have been sent and paid for since. If you cannot tell, wait for the next month.

`replay` first looks whether it has every right, and whether each id is still the same person. If not, it changes nothing. It also refuses a backup from before the owners were set (no `claim-old` in it, and rows without an owner) once the ledger has a deletion that the backup does not know: nobody can tell what in it was deleted, so use a later backup. Make one right after `claim-old --apply`. It also refuses while a deletion is not finished: only the database where that began knows all that was spent. Repeat `delete` there first. If that database is lost, the backup stays closed until someone has worked out the costs by hand. There is no command for that.

A hosted API has its own copy of the ledger, taken from a secret when its container starts. Nothing carries a deletion or a `replay` over to it: after one, it refuses everything until the secret is updated from the ledger file and the container restarted, and the command does not wait for paid requests that the hosted API is sending. Stop the API first.

If the member is the one in the Worker setting `PILOT_SUBJECT` (see "Hosting"), remove that setting too. Otherwise their sign-in can still start the API, which then refuses them.

What this cannot notice: an old copy of the ledger put back together with an old backup, in the very same database. Both then agree on a time before the deletion. So keep the ledger where only the newest copy exists, and never restore over the database in use.

The API's own role must be able to read `pg_control_system()` and `pg_control_checkpoint()`, which Postgres allows every role unless that was taken away. Otherwise all is refused. On Neon every branch and restore also has its own `neon.timeline_id`, which makes it another database here. The tests cover this on plain Postgres, not on Neon: whether the API's role may read all three there must be checked before hosting.

## Hosting

**The Worker is open**, for at most $3 of container time in a billing period. `cloud/src/approved.js` says so, with the period's first day and the use before opening from Cloudflare's own page. Deploy the commit before the one that opened it to shut it.

The page is on Vercel, the API and page reader are on Cloudflare Containers, and the database is on Neon. All of it is private.

```
(cd cloud && npx wrangler@4.177.0 deploy)   # the API and the page reader. Needs Docker and Node 22.19 or later
(cd web && vercel deploy --prod)            # the page
```

- The hosted API does not migrate the database when it starts. For a release with a new migration, close the site and run it by hand before the deploy: `cd api && DATABASE_URL=... uv run stack-finder migrate`.
- Every Vercel address needs a sign-in to the Vercel account. The page adds `API_TOKEN` to its calls, and Cloudflare refuses calls without it.
- The page reader has no address of its own. Only the API can reach it.
- Both containers sleep when nobody uses them. A person's call does not wake them, and gets 503. The one exception is the member whose Clerk user id is in the optional Worker setting `PILOT_SUBJECT`: their call starts the API and the page says when to try again. With the setting, everybody else gets 403, as a person who is not a member does; without it nobody's call wakes them.
- Once the Worker is open, Cloudflare runs the price job every day at 10:15 UTC. `npx wrangler@4.177.0 tail` and the dashboard show its log. Plans it holds keep their old price until someone decides: `cd api && DATABASE_URL=... uv run stack-finder prices held`, then `approve` or `reject`.
- `cloud/src/capacity.js` allows 20 runs a day, and 2 for each member. Each run also has its own AI spending limit. The API lets a member read 10 projects a day.
- A UTC month also has AI caps in the `month_limits` table: research $4 and prices $3. Change the row to change the cap. A lowered cap counts for every call that was not yet saved as paid, so 0 stops all paid calls at once. To stop everything, close the Worker too: nothing new starts then, and what already runs ends with the time set aside for it, after at most 8 minutes, or 16 for the price job.
- Cloudflare's secrets are `DATABASE_URL` (Neon's direct address, not the pooled one), `API_TOKEN` and `READER_TOKEN`. `ANTHROPIC_API_KEY` is optional. The three tokens must differ. Vercel's are `API_URL` and the same `API_TOKEN`, and the same `APP_ORIGIN`, `CLERK_ISSUER`, `CLERK_AUDIENCE` and `CLERK_JWT_KEY` as below, plus `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`, which is public and is what the sign-in page needs. It must never get `CLERK_SECRET_KEY` or `API_INTERNAL_TOKEN`.
- The API also needs these, and refuses every request while one is missing: `API_INTERNAL_TOKEN` (what Cloudflare proves itself with, never the same as `API_TOKEN`), `CLERK_SECRET_KEY`, `CLERK_JWT_KEY` (the public key, as PEM), `CLERK_ISSUER`, `CLERK_AUDIENCE` (`stack-finder`, which Clerk must be told to put in its session tokens) and `APP_ORIGIN` (the page's address, such as `https://example.com`). `STACK_FINDER_BUILD_ID` names the build. It and `CLERK_AUDIENCE` are plain settings in `cloud/wrangler.jsonc`; the others are Cloudflare secrets.
- The ledger of deletions is the secret `DELETION_LEDGER_JSON`, which each new API container writes to a private file. The Worker stays closed without it.
- Change `STACK_FINDER_BUILD_ID` with each release, in both places in `cloud/wrangler.jsonc`. The Worker gives no work to a container from another release, and replaces it at its next start.

## License

The code is under the [MIT license](LICENSE). Vendor logos and quoted text belong to their owners.
