import asyncio
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from stack_finder.db import Conn
from stack_finder.shapes import Category, Product, Story
from stack_finder.stories import hn
from stack_finder.stories.hn import fetch_hn as fetch_both
from stack_finder.stories.referrals import has_referral_link

NOW = datetime(2026, 12, 23, 12, tzinfo=UTC)
Answer = Callable[[httpx.Request], httpx.Response]


def product(
    name: str, category: Category = "database", url: str = "https://example.com"
) -> Product:
    id = name.lower().replace(" ", "-").replace(".", "-")
    return Product(id=id, name=name, vendor=name, category=category, url=url, sources=[], plans=[])


SUPABASE = product("Supabase")
CLERK = product("Clerk", "logins")
OTHER = "https://blog.example/post"


def hit(title: str = "Moving to Supabase", **changes: Any) -> dict[str, Any]:
    return {
        "objectID": "123",
        "title": title,
        "url": f"https://blog.example/{abs(hash(title))}",
        "created_at": "2026-05-06T10:00:00Z",
        "created_at_i": 1778061600,
    } | changes


class HackerNews(httpx.AsyncClient):
    """Stands in for the search and records what was asked."""

    def __init__(self, answer: Answer) -> None:
        self.asked: list[httpx.Request] = []

        def handle(request: httpx.Request) -> httpx.Response:
            self.asked.append(request)
            return answer(request)

        super().__init__(transport=httpx.MockTransport(handle))


def hits(*found: dict[str, Any]) -> HackerNews:
    body = json.dumps({"hits": found})  # escapes odd characters, as a real server does
    return HackerNews(lambda _: httpx.Response(200, text=body))


async def fetch_hn(db: Conn, products: list[Product], **more: Any) -> list[Story]:
    stories, _ = await fetch_both(db, products, **more)
    return stories


async def cached(db: Conn) -> list[tuple[Any, ...]]:
    rows = await db.execute(
        "select product_id, source, jsonb_array_length(stories), fetched_at, expires_at "
        "from stories_cache"
    )
    return await rows.fetchall()


# --- 1. Links and dates ---


async def test_a_story_has_a_link_a_date_and_its_source(db: Conn) -> None:
    client = hits(
        hit("Supabase review", url="https://blog.example/review"),
        hit("Ask HN: Is Supabase any good?", url=None, objectID="42"),
        hit("Supabase without seconds", created_at_i=None),
    )
    article, ask, no_seconds = await fetch_hn(db, [SUPABASE], now=NOW, client=client)
    assert article.url == "https://blog.example/review"
    assert ask.url == "https://news.ycombinator.com/item?id=42"
    for story in (article, ask, no_seconds):
        assert story.product_id == "supabase"
        assert story.source == "hacker_news"
        assert story.published_at == datetime(2026, 5, 6, 10, tzinfo=UTC)
        assert story.published_at.utcoffset() == timedelta(0)
    [request] = client.asked
    assert request.url.copy_with(query=None) == "https://hn.algolia.com/api/v1/search"
    assert request.url.params["tags"] == "story"
    assert request.url.params["query"] == "Supabase"


@pytest.mark.parametrize(
    "url",
    [
        "https://[broken",
        "https://?q=no-host",
        "ftp://a.example",
        "a b",
        "https://a.example:abc",
        "https://a.example:65536",
        "https://a.example/\ud800",
        "https://a.example/How-I-Reduced-My-Bill-by-92%",
    ],
)
async def test_a_broken_link_becomes_the_hacker_news_page(db: Conn, url: str) -> None:
    [story] = await fetch_hn(db, [SUPABASE], now=NOW, client=hits(hit(url=url)))
    assert story.url == "https://news.ycombinator.com/item?id=123"


async def test_a_story_without_a_real_date_or_title_is_left_out(db: Conn) -> None:
    client = hits(
        hit("Supabase, no date", created_at_i=False, created_at=None),
        hit("Supabase\0 release"),
        hit("Supabase \ud800"),
        hit(),
    )
    stories = await fetch_hn(db, [SUPABASE], now=NOW, client=client)
    assert [s.title for s in stories] == ["Moving to Supabase"]


# --- 2. Referral links ---


@pytest.mark.parametrize(
    "url",
    [
        "https://vultr.example/?ref=123",
        "https://tool.example/?utm_source=x&via=ana",
        "https://tool.example/?aff=9",
        "https://tool.example/?partner=ana",
        "https://railway.example?referralCode=ana",
        "https://tool.example/?referral-code=ana",
        "https://tool.example/ref/ana",
        "https://tool.example/signup/invite/ana",
        "https://amzn.to/3xyz",
        "https://tool.pxf.io/abc",
        "https://www.amazon.co.uk/dp/B01?tag=ana-20",
    ],
)
def test_referral_links_are_flagged(url: str) -> None:
    assert has_referral_link(url)
    assert has_referral_link("https://blog.example", f"I moved to it ({url}).")


@pytest.mark.parametrize(
    "url",
    [
        "https://tool.example/?reference=docs",
        "https://tool.example/docs/reference/api",
        "https://tool.example/docs/ref/api",
        "https://docs.djangoproject.com/en/5.0/ref/settings/",
        "https://tool.example/blog/referral-programs-explained",
        "https://tool.example/partners",
        "https://tool.example/?preview=1&tag=postgres",
        "https://github.com/tool/tool?ref=main",
        "https://discord.com/invite/abc",
        "https://notamzn.to/abc",
        "https://[broken",
        "",
    ],
)
def test_clean_links_are_not_flagged(url: str) -> None:
    assert not has_referral_link(url)
    assert not has_referral_link("https://blog.example", f"See {url} for more.")


@pytest.mark.parametrize(
    ("text", "flagged"),
    [
        ("Here is my referral link", True),
        ("This post contains affiliate links.", True),
        ("Some of these are referral links", True),
        ("Partner links below", True),
        ("My referral codes", True),
        ("Sponsored by Example", True),
        ("Sign up using my link", True),
        ("Sign up and get $200 credit", True),
        ("get $1,000 in free credits", True),
        ("There are no affiliate links here", False),
        ("This is not a referral link", False),
        ("Should you move to it? No\nSponsored by Example", True),
        ("New users get 5 credits", False),
        ("How we built a referral program", False),
        ("A link to the credit card docs", False),
    ],
)
def test_disclosures(text: str, flagged: bool) -> None:
    assert has_referral_link("https://blog.example", text) is flagged


async def test_stories_carry_the_flag(db: Conn) -> None:
    client = hits(
        hit("Supabase, clean", url="https://tool.example/docs/reference"),
        hit("Supabase, link", url="https://tool.example/?ref=ana"),
        # Hacker News sends text as HTML.
        hit(
            "Supabase, text",
            story_text="Try https:&#x2F;&#x2F;tool.example&#x2F;?a=1&amp;ref=ana<p>",
        ),
    )
    stories = await fetch_hn(db, [SUPABASE], now=NOW, client=client)
    assert [s.has_referral for s in stories] == [False, True, True]
    client = hits(hit("Supabase review (sponsored by Supabase)"))
    [titled] = await fetch_hn(db, [SUPABASE], now=NOW + timedelta(days=2), client=client)
    assert titled.has_referral


# --- 3. The cache ---


async def test_a_fresh_cache_is_reused_and_an_old_one_is_read_again(db: Conn) -> None:
    first = await fetch_hn(db, [SUPABASE], now=NOW, client=hits(hit("Supabase, old")))
    expires = NOW + timedelta(hours=24)
    assert await cached(db) == [("supabase", "hacker_news", 1, NOW, expires)]

    client = hits(hit("Supabase, new"), hit("Supabase, newer"))
    just_before = expires - timedelta(seconds=1)
    assert await fetch_hn(db, [SUPABASE], now=just_before, client=client) == first
    assert client.asked == []

    again = await fetch_hn(db, [SUPABASE], now=expires, client=client)
    assert [s.title for s in again] == ["Supabase, new", "Supabase, newer"]
    assert len(client.asked) == 1
    assert await cached(db) == [
        ("supabase", "hacker_news", 2, expires, expires + timedelta(hours=24))
    ]


async def test_finding_nothing_is_cached_and_another_source_is_left_alone(db: Conn) -> None:
    await db.execute(
        "insert into stories_cache values ('supabase', 'youtube', '[]', %s, %s)",
        [NOW, NOW + timedelta(days=1)],
    )
    client = hits()
    assert await fetch_hn(db, [SUPABASE], now=NOW, client=client) == []
    assert await fetch_hn(db, [SUPABASE], now=NOW, client=client) == []
    assert len(client.asked) == 1
    assert {row[1] for row in await cached(db)} == {"youtube", "hacker_news"}


async def test_the_cache_is_saved_for_other_connections(db: Conn, db_url: str) -> None:
    await fetch_hn(db, [SUPABASE], now=NOW, client=hits(hit()))
    async with await Conn.connect(db_url) as other:
        assert len(await cached(other)) == 1


# --- 4. Failures ---


def _times_out(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("slow", request=request)


@pytest.mark.parametrize(
    "answer",
    [
        _times_out,
        lambda _: httpx.Response(503),
        lambda _: httpx.Response(302, headers={"location": "https://elsewhere.example"}),
        lambda _: httpx.Response(200, text="<html>not json"),
        lambda _: httpx.Response(200, json=["not", "an", "object"]),
        lambda _: httpx.Response(200, json={"message": "no hits"}),
        lambda _: httpx.Response(200, json={"hits": [{"title": None}, "junk"]}),
    ],
)
async def test_a_failure_gives_nothing_and_is_not_cached(
    db: Conn, answer: Answer, caplog: pytest.LogCaptureFixture
) -> None:
    assert await fetch_both(db, [SUPABASE], now=NOW, client=HackerNews(answer)) == (
        [],
        {"supabase"},
    )
    assert await cached(db) == []
    assert "failed for supabase" in caplog.text


async def test_one_failure_or_bad_hit_does_not_lose_the_rest(db: Conn) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["query"] == "Heroku":
            return httpx.Response(500)
        return httpx.Response(200, json={"hits": [{"title": "Supabase, no date"}, hit()]})

    products = [product("Heroku"), SUPABASE]
    stories, failed = await fetch_both(db, products, now=NOW, client=HackerNews(answer))
    assert failed == {"heroku"}
    assert [s.title for s in stories] == ["Moving to Supabase"]
    assert [row[0] for row in await cached(db)] == ["supabase"]


async def test_a_search_without_an_answer_is_asked_again(
    db: Conn, monkeypatch: pytest.MonkeyPatch
) -> None:
    """All 14 failures in the live log of 24 and 25 December 2026 were a wait that ran out."""
    monkeypatch.setattr(hn, "WAITS_S", (0.05, 5))
    asked = 0

    async def handle(_: httpx.Request) -> httpx.Response:
        nonlocal asked
        asked += 1
        if asked == 1:
            await asyncio.sleep(10)
        return httpx.Response(200, json={"hits": [hit()]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        stories, failed = await fetch_both(db, [SUPABASE], now=NOW, client=client)
    assert [s.title for s in stories] == ["Moving to Supabase"]
    assert (asked, failed) == (2, set())


async def test_only_a_search_without_an_answer_is_asked_again(db: Conn) -> None:
    for answer, times in ((_times_out, 2), (lambda _: httpx.Response(429), 1)):
        client = HackerNews(answer)
        await fetch_hn(db, [SUPABASE], now=NOW, client=client)
        assert len(client.asked) == times


# --- 5. Relevance and the limit ---


@pytest.mark.parametrize(
    ("tool", "title", "url", "kept"),
    [
        (product("Render", "app_hosting"), "Render pricing", "https://render.com/pricing", True),
        (product("Render", "app_hosting"), "An outage", "https://status.render.com/1", True),
        (product("Render", "app_hosting"), "Thoughts on Render.com", "https://a.example", True),
        (product("Render", "app_hosting"), "Heroku vs. Render", "https://a.example", True),
        (product("Render", "app_hosting"), "How to render text", "https://a.example", False),
        (product("Render", "app_hosting"), "Render a map", "https://notrender.com", False),
        # The rock magazine, and blogs that Polar hosts for other people
        (product("Creem", "payments"), "Creem: the payment platform", "https://a.example", True),
        (product("Creem", "payments"), "A new dashboard", "https://www.creem.io/blog/1", True),
        (product("Creem", "payments"), "Creem Magazine is back", "https://a.example", False),
        (product("Creem", "payments"), "Syd Barrett", "https://a.example/creem-1973", False),
        (product("Polar", "payments"), "Polar.sh now has Astro", "https://polar.sh/b/1", True),
        (product("Polar", "payments"), "Let's fix funding", "https://blog.polar.sh/v1", True),
        (product("Polar", "payments"), "A Better Regex", "https://polar.sh/a/regex", False),
        (product("Render Postgres"), "Render Postgres review", "https://a.example", True),
        (product("Render Postgres"), "Postgres PITR", "https://render.com/blog/pitr", True),
        (product("Render Postgres"), "How to render Postgres plans", "https://a.example", False),
        (product("Render Postgres"), "Render cron jobs", "https://render.com/cron", False),
        (product("Neon"), "Neon Postgres vs. Aurora", "https://a.example", True),
        (product("Neon"), "Neon is GA", "https://neon.tech/blog/neon-ga", True),
        (product("Neon"), "Neon Genesis Evangelion", "https://a.example", False),
        (product("Railway", "app_hosting"), "Swiss Railway clocks", "https://a.example", False),
        (product("Railway", "app_hosting"), "My game", "https://x.up.railway.app", False),
        (product("Fly.io", "app_hosting"), "From EC2 to Fly.io", "https://a.example", True),
        (product("Fly.io", "app_hosting"), "Why we fly", "https://a.example", False),
        (product("Aiven for PostgreSQL"), "Aiven Postgres tuning", "https://a.example", True),
        (product("Aiven for PostgreSQL"), "Kafka", "https://aiven.io/kafka", False),
        (SUPABASE, "Our new dashboard", "https://supabase.com/blog/x", True),
        (SUPABASE, "Firebase news", "https://a.example", False),
        # Companies that do more than take payments
        (product("Stripe", "payments"), "Integrating Stripe Payments", "https://a.example", True),
        (product("Stripe", "payments"), "Managed", "https://docs.stripe.com/payments/m", True),
        (product("Stripe", "payments"), "Stripe Atlas", "https://stripe.com/atlas", False),
        (product("Stripe", "payments"), "Interviewing at Stripe", "https://a.example", False),
        (product("PayPal", "payments"), "PayPal payments go through", "https://a.example", True),
        (product("PayPal", "payments"), "PayPal buys Honey", "https://paypal.com/news", False),
        # Rivals, in words from real titles
        (CLERK, "Stack Auth (YC S24) - An Open-Source Auth0/Clerk Alternative", OTHER, False),
        (CLERK, "Stack, an open-source Clerk/Firebase Auth alternative", OTHER, False),
        (CLERK, "Oneloop - It's Like Auth0/Clerk, for your API", OTHER, False),
        (CLERK, "Clerk vs. Auth0 vs. Keycloak vs. FusionAuth", OTHER, True),
        (product("Auth0"), "Ory Kratos, an open source Auth0 / Clerk alternative", OTHER, False),
        (product("Auth0"), "Auth0 OSS alternative Ory Kratos now with SMS", OTHER, False),
        (product("Auth0"), "Goodbye Auth0", OTHER, True),
        (product("Mailgun"), "Postal, alternative to Mailgun or Sendgrid", OTHER, False),
        (product("Mailgun"), "Postal, alternative to Sendgrid or Mailgun", OTHER, False),
        (product("Resend", "email"), "Resend-style email on your own AWS SES", OTHER, False),
        (SUPABASE, "Supabase (YC S20) - An open source Firebase alternative", OTHER, True),
        (SUPABASE, "Supabase is an open source Firebase alternative", OTHER, True),
    ],
)
async def test_only_stories_about_the_product_are_kept(
    db: Conn, tool: Product, title: str, url: str, kept: bool
) -> None:
    stories = await fetch_hn(db, [tool], now=NOW, client=hits(hit(title, url=url)))
    assert len(stories) == kept


async def test_only_the_last_five_years_are_asked_for(db: Conn) -> None:
    client = hits()
    await fetch_hn(db, [SUPABASE], now=NOW, client=client)
    [oldest] = re.findall(r"^created_at_i>(\d+)$", client.asked[0].url.params["numericFilters"])
    assert datetime.fromtimestamp(int(oldest), UTC).date().isoformat() == "2021-12-24"


async def test_the_limit_holds_for_new_and_cached_stories(db: Conn) -> None:
    same = hit("Supabase 0", url="https://elsewhere.example")
    client = hits(
        hit("Unrelated"), hit("Supabase 0"), same, *(hit(f"Supabase {i}") for i in range(1, 9))
    )
    assert [s.title for s in await fetch_hn(db, [SUPABASE], now=NOW, client=client)] == [
        "Supabase 0",
        "Supabase 1",
        "Supabase 2",
    ]
    for limit in (1, 5):
        stories = await fetch_hn(db, [SUPABASE], now=NOW, client=client, limit_per_product=limit)
        assert len(stories) == limit
    assert len(client.asked) == 1


async def test_at_most_five_searches_run_at_once(db: Conn) -> None:
    running = most = 0

    async def handle(_: httpx.Request) -> httpx.Response:
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.01)
        running -= 1
        return httpx.Response(200, json={"hits": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        await fetch_hn(db, [product(f"Tool {i}") for i in range(12)], now=NOW, client=client)
    assert most == 5
