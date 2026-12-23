# firecrawl-local and Chromium. The Chrome sandbox stays on, so run it with chromium-seccomp.json.
FROM rust:1.92-slim-bookworm@sha256:f1f73538ebe623fd3673a35aff3df358ae1084c64c55646516e5b17b321b6c9b AS build
# The same file `cargo install firecrawl-local` downloads. Its Cargo.lock pins the rest.
ADD --checksum=sha256:695214611dce0881c25c5677ec70674c330e1f7a81297eb50b91273086e8e79c \
    https://static.crates.io/crates/firecrawl-local/firecrawl-local-0.1.0.crate /tmp/reader.crate
RUN mkdir /src && tar -xzf /tmp/reader.crate -C /src --strip-components=1 \
    && cargo install --locked --path /src --root /out

FROM debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
# Debian as it was on this day, so a rebuild gets the same Chromium. Move it on for security fixes.
ARG DEBIAN_DAY=20261223T000000Z
ARG CHROMIUM=156.0.8078.159-1~deb12u1
RUN sed -i "s|http://deb.debian.org/debian|http://snapshot.debian.org/archive/debian|; /^URIs/s|\$|/$DEBIAN_DAY|" \
        /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Check-Valid-Until=false -o Acquire::Retries=5 update \
    && apt-get -o Acquire::Retries=5 install -y --no-install-recommends \
        ca-certificates chromium=$CHROMIUM fonts-liberation \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --create-home reader
COPY --from=build /out/bin/firecrawl-local /usr/local/bin/
COPY healthcheck.sh /usr/local/bin/
ENV FIRECRAWL_CLOUD=off FIRECRAWL_CHROME_PATH=/usr/bin/chromium
USER 10001:10001
EXPOSE 3002
# FIRECRAWL_LOCAL_TOKEN must be set: it refuses to listen here without one.
CMD ["firecrawl-local", "serve", "--host", "0.0.0.0", "--allowed-host", "reader"]
