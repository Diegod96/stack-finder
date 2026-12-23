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
