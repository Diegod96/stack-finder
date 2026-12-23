# Stack Finder

Find the right software, tools and tech stack for your project.

Give it a public GitHub link, a live site or a description. It works out what the project needs, compares real plans using checked vendor facts, and recommends one, with the runner-up and what would change the answer.

The first version covers databases, app hosting and servers.

Status: just started. The page shows a made-up sample.

## Run it

You need Docker, [uv](https://docs.astral.sh/uv/), Node 22 and pnpm.

```
make check   # set up and run every check
make api     # then, in another terminal:
make web
make ports   # where to open it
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
