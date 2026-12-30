# Stack Finder

Find the right software, tools and tech stack for your project.

Give it a public GitHub link, a live site or a description. It works out what the project needs, compares real plans using checked vendor facts, and recommends one, with the runner-up and what would change the answer.

It covers databases, app hosting, servers, logins, payments, email and AI models.

To see it work, press **Open the demo**: a recorded run of a real public project. It makes no AI calls.

Status: it works on real projects, for one person: its owner. It has no sign-in of its own, so whoever reaches it can use it. Put it on the internet only behind something that asks who is there. In a blind test on seven projects it had never seen, 97.5% of its facts and 5 of 7 picks were right: [how accurate it is](docs/accuracy.md).

## Run it

You need Docker, [uv](https://docs.astral.sh/uv/), Node 22 and pnpm.

```
make setup   # set up a new checkout without the checks
make check   # set up and run every check
make api     # the API, and in another terminal:
make web     # the page. `make ports` says where
make preview # the page with made-up vendors, offline, to look at in a browser
```

Every project and run belongs to the owner, who is made together with the database's ledger (see "The owner"). `make setup` does that for a new checkout. The page proves itself with `API_TOKEN`, and the API expects `API_INTERNAL_TOKEN`. `make api` and `make web` use the same one on this machine; Cloudflare swaps it when hosted. Without `ANTHROPIC_API_KEY` no AI is asked, and a report says that it has no written explanation.

With only `make api` and `make web`, reading a project works, but a comparison never starts: the API answers "This start was not checked first", because only the Worker does that check. `make preview` shows a whole run, offline.

The API can serve the two bundled reports alone, with no database or keys:

```
cd api && uv run uvicorn stack_finder.demo:app --port 30000
curl http://127.0.0.1:30000/api/reports/demo
```

### All layers together, offline

`make check-layers` builds the page and runs it with the Worker's code, the API and a database of its own, over real HTTP. Web pages and AI are stand-ins, so it calls nobody and costs nothing. It needs `make setup` once, and is part of `make check`. `cloud/test/layers.test.mjs` is the test, and `api/tests/serve.py` says how to run that API by hand.

`make preview` runs the same three layers to look at in a browser, and needs `make setup` once too. It prints an address for a report, and takes lines such as `down` and `up` to stop and start the API. `lose` loses the answer to the next start after it was saved, and `calls` counts what was asked, started and paid for. Type `help` for the rest.

### What an error means

| Status | Who says it | What it means |
|---|---|---|
| 401, 403, 404, 413, 415, 422, 429 | any layer, the same everywhere | the request was refused. Trying it again unchanged does not help, except after a wait for 429. 401 means that the layer before it sent the wrong token |
| 400 | any layer | the address cannot be read, or a start has no valid key or was not checked first |
| 409 | the Worker or the API | the key of this start was already used to ask for something else, or a newer edit took the place of an older one |
| 502 | the page or the Worker | what came back from the next layer was not an answer from Stack Finder: nothing, a crash, a redirect or a web page |
| 503 | the page | its settings are missing or wrong |
| 503 | the Worker | it is closed or busy, or the API is still starting. These have the header `x-no-capacity`. With `retry-after` it is starting and nothing was accepted, so the page asks again by itself, at most eight times in a row |
| 503 | the API | it has no ledger of deletions, or one that does not match the database (see "Delete the owner"), or not exactly one owner |
| 503 | the API | too many calls are waiting, or starting a run took too long. Both proxies pass it on |

After a 502 or 503 to a start, the run may exist. The Worker looks for it, and it goes on only if the API had accepted it.

The start page lists the owner’s ten latest completed reports. Reopening a setup reads the saved project and applies edits kept in this tab. No project text goes in the address.

The page gives each start a key. Asking again with the same key and the same request finds the run that it began, and never begins a second one, not even when the day's runs are used up. The database keeps the key for as long as the run. While an answer is uncertain, this tab keeps the key with the setup so it survives a reload. Reopening a setup never starts a run. If the first try took one of the day's runs but left no run, asking again stays 503: only a new start can begin one.

## Run it in containers

This is optional and only for this machine. It builds two Linux images: the API, and the page reader with its own Chromium.

```
make up      # build, migrate, start and wait until both are ready
make down    # stop both, keep the database
make clean   # delete this checkout's database, containers, images and ledger
```

- The API is on `127.0.0.1`, on the same port as `make api`, so stop that one first. The page reader has no port. Only the API can call it, with a password made for each `make up`.
- The containers get no keys, so the AI and Firecrawl's paid service stay off.
- The containers have no API settings or ledger of deletions, so the API refuses every call from the page. Use `make api` and `make web` here, or `make preview`.
- `make up` prints the command that runs the price job there. That job now needs a ledger of deletions (see "Delete the owner"), which the containers do not have, so it refuses.
- `API_MEMORY=1g READER_MEMORY=3g make up` changes the memory limits. The defaults are 512 MB and 1.5 GB.
- Chrome keeps its sandbox. That needs `docker/reader/chromium-seccomp.json`, which is Docker's own default filter plus `chroot`, `clone`, `setns` and `unshare`.
- `docker/reader/Dockerfile` takes Chromium from Debian as it was on one day. Move `DEBIAN_DAY` and `CHROMIUM` on to get security fixes.

`make bench ARGS="native docker --out /a/folder/outside/git"` times the containers against this Mac. `bench/run.py` says how. Run one at a time, with nothing else heavy going on.

## The owner

The API works for exactly one member, the owner, and refuses everything when there is none or more than one. A new database gets its owner and its ledger from `stack-finder deletion new`, after `stack-finder migrate`. The database keeps the word member, and could hold more than one again. Never add or switch on a second member while a run is at work: a paid request that is being sent at that moment still goes out.

The commands below are for a database that gets its owner another way. Both need `DATABASE_URL` and `DELETION_LEDGER`, and take what they need on standard input, not as arguments.

```
stack-finder members add < who                  # {"issuer": …, "subject": …}, prints the owner id
stack-finder members claim-old < claim          # {"owner_id": …, "proof": …, "approved_by": …}, only counts
stack-finder members claim-old --apply < claim  # gives them what was saved before anything had an owner
```

**A claim can never be changed or taken back.** Before `--apply`, check that the owner id is the right person's, and read the counts of the run without it.

**The first time, on a database from before owners:** stop the old API and its daily job, then run `stack-finder migrate`. It gives up after waiting 10 seconds for something else that uses the database, and changes nothing. After it, never run the old version on that database again: it knows nothing of owners or of who was deleted. To go back, keep the Worker shut and keep this code.

## Delete the owner

Only at the command line, by an operator, never through the page or the API. The API can go on meanwhile. It needs `DELETION_LEDGER`, and the command also needs `DELETION_DATABASE_URL`:

- `DELETION_LEDGER`: a private file (mode 600) outside the database that lists every deletion. The API reads it before it shows, resumes or pays for anything, and answers 503 without it. Never put it in the same backup as the database. Always use the newest copy. The API and the command must use the same file on the same machine, and both must be able to make files beside it: one for each member while something is paid for them. Without that nothing is paid for.
- `DELETION_DATABASE_URL`: a database role for this only. `deletion grants NAME` prints what it needs. It never falls back to `DATABASE_URL`. The first run makes tables of its own, so give the rights again after it. Until then the command says what is missing and changes nothing.

For a new database, `deletion new` also needs `insert` on `members` to add the owner; `deletion grants` does not give it. Give it for that one command, then take it back:

```sql
grant insert on members to NAME;
revoke insert on members from NAME;
```

If that command is cut off, repeat it. If it then says that there already is a file, and `members` and `deletions` are both empty and the file lists no deletions, remove the file and repeat it once more.

```
stack-finder deletion new              # once, for a database that has no members yet. Adds the owner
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
- `no`: nothing has changed. **The site still works for them**, and what runs for them goes on.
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
- **Every Vercel address must need a sign-in to the Vercel account** (Vercel's Deployment Protection, for all deployments). It is the only thing that keeps others out: Stack Finder itself does not ask who somebody is. The page adds `API_TOKEN` to its calls, and Cloudflare refuses calls without it.
- The page reader has no address of its own. Only the API can reach it.
- Both containers sleep when nobody uses them. A call from the page starts the API, and is told when to try again.
- Once the Worker is open, Cloudflare runs the price job every day at 10:15 UTC. `npx wrangler@4.177.0 tail` and the dashboard show its log. Plans it holds keep their old price until someone decides: `cd api && DATABASE_URL=... uv run stack-finder prices held`, then `approve` or `reject`.
- `cloud/src/capacity.js` allows 20 runs a day, and 2 for the owner. Each run also has its own AI spending limit. The API reads at most 10 projects a day.
- A UTC month also has AI caps in the `month_limits` table: research $4 and prices $3. Change the row to change the cap. A lowered cap counts for every call that was not yet saved as paid, so 0 stops all paid calls at once. To stop everything, close the Worker too: nothing new starts then, and what already runs ends with the time set aside for it, after at most 8 minutes, or 16 for the price job.
- Cloudflare's secrets are `DATABASE_URL` (Neon's direct address, not the pooled one), `API_TOKEN`, `API_INTERNAL_TOKEN`, `READER_TOKEN` and `APP_ORIGIN`. `ANTHROPIC_API_KEY` is optional. The three tokens must differ. Vercel's are `API_URL`, the same `API_TOKEN`, and the same `APP_ORIGIN`. It must never get `API_INTERNAL_TOKEN`.
- The Worker and the API are given `API_INTERNAL_TOKEN` (what Cloudflare proves itself with, never the same as `API_TOKEN`) and `APP_ORIGIN` (the page's address, such as `https://example.com`). Both refuse every request while one of them is missing or malformed. `STACK_FINDER_BUILD_ID` names the build. It is a plain setting in `cloud/wrangler.jsonc`; the others are Cloudflare secrets.
- The ledger of deletions is the secret `DELETION_LEDGER_JSON`, which each new API container writes to a private file. The Worker stays closed without it.
- Change `STACK_FINDER_BUILD_ID` with each release, in both places in `cloud/wrangler.jsonc`. The Worker gives no work to a container from another release, and replaces it at its next start.

## License

The code is under the [MIT license](LICENSE). Vendor logos and quoted text belong to their owners.
