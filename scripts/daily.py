#!/usr/bin/env python3
"""ai-radar daily collector.

Fetches free public sources (Hacker News, GitHub Search, RSS/Atom blogs,
arXiv), dedupes against seen.json, writes today's digest, appends new
finds to the catalogs/backlog, and refreshes the README index.

Stdlib only -- no pip installs, no API keys required.
Optional: GITHUB_TOKEN env var (GitHub Actions provides one automatically)
raises GitHub Search rate limits.

Idempotent: if today's digest already exists, exits 0 without changes.
That is what makes the evening fallback cron safe.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

TZ_NAME = "Asia/Kolkata"
UA = "ai-radar/1.0 (+https://github.com/iamsainikhil/ai-radar)"
TIMEOUT = 20
GITHUB_USER = "iamsainikhil"  # public stars monitored daily; override via AI_RADAR_GITHUB_USER

RELEVANCE = (
    "ai", "llm", "agent", "model", "gpt", "claude", "gemini", "llama",
    "mcp", "copilot", "cursor", "codex", "chatbot", "openai", "anthropic",
    "hugging face", "inference", "benchmark", "diffusion", "fine-tun",
    "rag ", "embedding", "skill",
)
SKILL_WORDS = (
    "agent", "mcp", "skill", "workflow", "copilot", "cursor", "claude code",
    "codex", "devin", "aider", "swarm", "multi-agent", "autonomous",
)
MODEL_WORDS = (
    "model", "gpt-", "announc", "launch", "release", "benchmark", "llama",
    "gemini", "deepseek", "qwen", "mistral", "parameter",
)
APP_WORDS = (
    "tool", "app ", "browser", "editor", "sdk", "api", "startup",
    "product", "extension", "plugin",
)

RSS_FEEDS = [
    ("OpenAI Blog", "https://openai.com/news/rss.xml", True),
    # Anthropic publishes no public RSS feed (checked 2026-12-14).
    # DeepMind's RSS works locally but is blocked from GitHub Actions
    # runners (returns HTML, verified 2026-12-14), so it is not used.
    ("Hugging Face Blog", "https://huggingface.co/blog/feed.xml", True),
    ("Simon Willison", "https://simonwillison.net/atom/everything/", False),
    ("The Decoder", "https://the-decoder.com/feed/", False),
    ("Ars Technica AI", "https://arstechnica.com/ai/feed/", False),
]


def today_ist() -> datetime:
    if ZoneInfo is not None:
        return datetime.now(ZoneInfo(TZ_NAME))
    return datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)


def clean(text: str, limit: int = 200) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"\s*\u2014\s*", ", ", text)  # normalise em dashes out of harvested text
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:  # cut on a word boundary, never mid-word
        cut = text[: limit - 1]
        cut = cut.rsplit(" ", 1)[0] if " " in cut else cut
        return cut + "…"
    return text


def canon_url(url: str) -> str:
    url = (url or "").strip()
    try:
        p = urllib.parse.urlparse(url)
        q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query)
             if not k.startswith("utm_") and k not in ("fbclid", "ref")]
        return urllib.parse.urlunparse(
            (p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/") or "/",
             p.params, urllib.parse.urlencode(sorted(q)), ""))
    except Exception:
        return url.rstrip("/")


def title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def fetch(url: str, token: str = "", accept: str = "") -> bytes:
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": accept or "application/json, application/xml, text/xml, */*"})
    if token and "api.github.com" in url:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read()


def fetch_json(url: str, token: str = "", accept: str = ""):
    return json.loads(fetch(url, token, accept).decode("utf-8", "replace"))


def classify(title: str, url: str, source_kind: str) -> str:
    t = (title + " " + url).lower()
    if source_kind.startswith("starred"):
        return "starred"
    if source_kind == "following":
        return "following"
    if source_kind == "github-awesome":
        return "awesome"
    if source_kind == "github":
        return "awesome" if title.split("/")[-1].lower().startswith("awesome-") else "repos"
    if source_kind == "arxiv":
        return "papers"
    if source_kind == "hackernews":
        return "signals"
    if any(w in t for w in SKILL_WORDS):
        return "skills"
    if any(w in t for w in MODEL_WORDS):
        return "models"
    if any(w in t for w in APP_WORDS):
        return "apps"
    return "blogs"


def relevant(title: str, body: str) -> bool:
    t = (title + " " + body).lower()
    for w in RELEVANCE:
        w = w.strip()
        # Short terms need word boundaries ("ai" in "said" must not match).
        if len(w) <= 3:
            if re.search(rf"\b{re.escape(w)}\b", t):
                return True
        elif w in t:
            return True
    return False


# ---------------------------------------------------------------- sources

def collect_hn(now: datetime, status: list) -> list:
    items, since = [], int((now - timedelta(hours=48)).timestamp())
    for q in ("AI agent", "LLM", "Claude", "MCP", "OpenAI", "coding agent"):
        url = ("https://hn.algolia.com/api/v1/search_by_date?"
               + urllib.parse.urlencode({
                   "query": q, "tags": "story", "hitsPerPage": 12,
                   "numericFilters": f"created_at_i>{since}"}))
        try:
            data = fetch_json(url)
        except Exception as e:  # noqa: BLE001
            status.append(f"Hacker News ({q}): FAILED {e}")
            continue
        status.append(f"Hacker News ({q}): ok")
        for h in data.get("hits", []):
            if not relevant(h.get("title") or "", ""):
                continue
            link = h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}"
            items.append({
                "title": clean(h.get("title") or "", 160), "url": link,
                "source": "Hacker News", "kind": "hackernews",
                "meta": f"{h.get('points', 0)} pts", "score": h.get("points", 0),
                "excerpt": clean(h.get("story_text") or "", 160),
            })
    return items


def collect_github(now: datetime, token: str, status: list) -> list:
    items = []
    d7 = (now - timedelta(days=7)).date().isoformat()
    d30 = (now - timedelta(days=30)).date().isoformat()
    queries = [
        ("topic ai-agent, 7d", f"topic:ai-agent created:>{d7}"),
        ("topic mcp, 30d", f"topic:mcp created:>{d30} stars:>5"),
        ("topic llm, 7d", f"topic:llm created:>{d7} stars:>20"),
        ("keyword ai-agents, 7d", f"ai-agents created:>{d7} stars:>50"),
        ("awesome lists, pushed 30d", f"in:name awesome stars:>200 pushed:>{d30}"),
    ]
    for label, q in queries:
        url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(
            {"q": q, "sort": "stars", "order": "desc",
             "per_page": 15 if label.startswith("awesome") else 8})
        try:
            data = fetch_json(url, token)
        except Exception as e:  # noqa: BLE001
            status.append(f"GitHub Search · {label}: FAILED {e}")
            continue
        status.append(f"GitHub Search · {label}: ok")
        for r in data.get("items", []):
            name = r.get("full_name") or ""
            desc = clean(r.get("description") or "", 160)
            topics = " ".join(r.get("topics") or [])
            repo_name = name.split("/")[-1].lower()
            is_awesome = label.startswith("awesome") or repo_name.startswith("awesome-")
            if label.startswith("awesome") and not relevant(name, f"{desc} {topics}"):
                continue
            items.append({
                "title": clean(name, 120),
                "url": r.get("html_url") or "",
                "source": "GitHub", "kind": "github-awesome" if is_awesome else "github",
                "meta": f"★ {r.get('stargazers_count', 0):,} · {r.get('language') or 'n/a'}",
                "score": r.get("stargazers_count", 0),
                "excerpt": desc,
            })
    if not items:
        items = collect_trending(status)
    return items


def collect_trending(status: list) -> list:
    """Fallback when the GitHub Search API is rate-limited: scrape the
    weekly trending page and keep AI-relevant repos."""
    items = []
    try:
        raw = fetch("https://github.com/trending?since=weekly").decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        status.append(f"GitHub Trending (fallback): FAILED {e}")
        return items
    status.append("GitHub Trending (fallback): ok")
    for block in re.split(r"<article\b", raw)[1:]:
        # Anchor on the <h2> repo heading -- earlier links in the block are
        # the star button (/login) and sponsor avatars (/sponsors/...).
        m = re.search(r'<h2[^>]*>.*?<a[^>]*href="/([\w.-]+)/([\w.-]+)"', block, re.S)
        if not m:
            continue
        name = f"{m.group(1)}/{m.group(2)}"
        dm = re.search(r'<p class="col-9[^>]*>(.*?)</p>', block, re.S) \
            or re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        desc = clean(dm.group(1), 160) if dm else ""
        if not relevant(name, desc):
            continue
        sm = re.search(r"([\d,]+)\s+stars (today|this week)", clean(block, 100000))
        items.append({
            "title": name, "url": f"https://github.com/{name}",
            "source": "GitHub Trending", "kind": "github",
            "meta": (f"★ {sm.group(1)} stars {sm.group(2)}" if sm else "trending this week"),
            "score": int(sm.group(1).replace(",", "")) if sm else 0,
            "excerpt": desc,
        })
        if len(items) >= 8:
            break
    return items


def collect_following(now: datetime, token: str, status: list, root: Path):
    """Check followed accounts for new follows and recent relevant
    pushes to their owned repos (max 2 per account, last 7 days).

    Returns (items, patterns, snapshot, total). New follows are diffed
    against data/following.json; the first run seeds the baseline
    silently. Most days this yields nothing, which is fine: the daily
    check is still logged in Sources & gaps and catalog/following.md.
    """
    user = os.environ.get("AI_RADAR_GITHUB_USER", GITHUB_USER)
    try:
        accounts = []
        for page in (1, 2):
            url = f"https://api.github.com/users/{user}/following?per_page=100&page={page}"
            data = fetch_json(url, token)
            if not data:
                break
            accounts.extend(data)
            if len(data) < 100:
                break
    except Exception as e:  # noqa: BLE001
        status.append(f"Following accounts: FAILED {e}")
        return [], {}, {}, 0

    snap_path = root / "data" / "following.json"
    old = {}
    if snap_path.exists():
        try:
            old = json.loads(snap_path.read_text(encoding="utf-8")).get("accounts", {})
        except Exception:
            old = {}
    baseline = not old

    snapshot, items = {}, []
    topics, langs = Counter(), Counter()
    recent_repos, failures = 0, 0
    for a in accounts:
        login = a.get("login") or ""
        if not login:
            continue
        snapshot[login] = {"type": a.get("type", ""), "html_url": a.get("html_url", "")}
        if not baseline and login not in old:
            items.append({
                "title": f"@{login}", "url": a.get("html_url") or f"https://github.com/{login}",
                "source": "Newly followed", "kind": "following",
                "meta": a.get("type") or "GitHub account",
                "score": 0, "excerpt": "", "_when": "9999",
            })
        try:
            repos = fetch_json(
                f"https://api.github.com/users/{login}/repos?type=owner"
                f"&sort=pushed&direction=desc&per_page=5", token)
        except Exception:  # noqa: BLE001
            failures += 1
            continue
        kept = 0
        for r in repos:
            if r.get("fork"):
                continue
            pushed = r.get("pushed_at", "")
            if not _is_recent(now, _parse_date(pushed)):
                continue
            desc = r.get("description") or ""
            topics_s = " ".join(r.get("topics") or [])
            if not relevant(r.get("full_name") or "", f"{desc} {topics_s}"):
                continue
            recent_repos += 1
            topics.update(r.get("topics") or [])
            if r.get("language"):
                langs[r["language"]] += 1
            stars = r.get("stargazers_count", 0)
            lang = r.get("language") or ""
            items.append({
                "title": clean(r.get("full_name") or "", 120),
                "url": r.get("html_url") or "", "source": "Followed account",
                "kind": "following",
                "meta": f"★ {stars:,} · pushed {pushed[:10]}" + (f" · {lang}" if lang else ""),
                "score": stars, "excerpt": clean(desc, 160), "_when": pushed,
            })
            kept += 1
            if kept >= 2:
                break
    items.sort(key=lambda i: i.get("_when", ""), reverse=True)
    status.append(f"Following accounts: ok ({len(snapshot)} followed checked, "
                  f"{recent_repos} recent relevant pushes"
                  + (f", {failures} lookups failed" if failures else "") + ")")
    patterns = {"username": user, "total": len(snapshot),
                "users": sum(1 for v in snapshot.values() if v.get("type") == "User"),
                "organizations": sum(1 for v in snapshot.values()
                                     if v.get("type") == "Organization"),
                "topics": topics.most_common(8), "languages": langs.most_common(5),
                "recent_repos": recent_repos}
    return items, patterns, snapshot, len(snapshot)


def collect_starred(now: datetime, token: str, status: list, root: Path):
    """Check public starred repos for newly starred / recently pushed
    repos and topic/language patterns.

    Returns (items, patterns, snapshot, total). The snapshot is diffed
    against data/starred.json (written by main on real runs) so updates
    are reported once, not every day. First run seeds the baseline and
    reports repos starred or pushed in the last 7 days.
    """
    user = os.environ.get("AI_RADAR_GITHUB_USER", GITHUB_USER)
    repos = []
    try:
        for page in (1, 2, 3):
            url = (f"https://api.github.com/users/{user}/starred?per_page=100"
                   f"&page={page}&sort=created&direction=desc")
            data = fetch_json(url, token, accept="application/vnd.github.star+json")
            if not data:
                break
            for w in data:
                if isinstance(w, dict) and "repo" in w:
                    repos.append((w["repo"], w.get("starred_at", "")))
                elif isinstance(w, dict):
                    repos.append((w, ""))
            if len(data) < 100:
                break
    except Exception as e:  # noqa: BLE001
        status.append(f"Your starred repos: FAILED {e}")
        return [], {}, {}, 0
    status.append(f"Your starred repos: ok ({len(repos)} public stars checked)")

    snap_path = root / "data" / "starred.json"
    old = {}
    if snap_path.exists():
        try:
            old = json.loads(snap_path.read_text(encoding="utf-8")).get("repos", {})
        except Exception:
            old = {}
    baseline = not old

    def recent(d, days=7):
        if d is None:
            return False
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return timedelta(0) <= (now - d) <= timedelta(days=days)

    snapshot, newly, updated = {}, [], []
    topics, langs = Counter(), Counter()
    for r, starred_at in repos:
        name = r.get("full_name") or ""
        if not name:
            continue
        pushed = r.get("pushed_at", "")
        lang = r.get("language") or ""
        stars = r.get("stargazers_count", 0)
        snapshot[name] = {
            "url": r.get("html_url") or "", "pushed_at": pushed,
            "starred_at": starred_at, "stars": stars, "language": lang,
            "topics": r.get("topics") or [],
            "description": clean(r.get("description") or "", 200),
        }
        topics.update(r.get("topics") or [])
        if lang:
            langs[lang] += 1
        base = {
            "title": clean(name, 120), "url": r.get("html_url") or "",
            "source": "GitHub stars", "score": stars,
            "excerpt": clean(r.get("description") or "", 160),
        }
        if (not baseline and name not in old) or (baseline and recent(_parse_date(starred_at))):
            newly.append({**base, "kind": "starred-new", "_when": starred_at,
                          "meta": f"★ {stars:,} · starred {starred_at[:10]}"
                                  + (f" · {lang}" if lang else "")})
        elif recent(_parse_date(pushed)) and relevant(
                name, f"{r.get('description') or ''} {' '.join(r.get('topics') or [])}") and (
                baseline or (old.get(name) or {}).get("pushed_at") != pushed):
            updated.append({**base, "kind": "starred-upd", "_when": pushed,
                            "meta": f"★ {stars:,} · pushed {pushed[:10]}"
                                    + (f" · {lang}" if lang else "")})
    newly.sort(key=lambda i: i.get("_when", ""), reverse=True)
    updated.sort(key=lambda i: i.get("_when", ""), reverse=True)
    patterns = {"username": user, "total": len(snapshot),
                "topics": topics.most_common(8), "languages": langs.most_common(5),
                "newly": newly, "updated": updated}
    return newly + updated, patterns, snapshot, len(snapshot)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(el, names, limit=300) -> str:
    for c in el:
        if _local(c.tag) in names:
            if _local(c.tag) == "link" and c.get("href"):
                return c.get("href")
            return clean("".join(c.itertext()), limit)
    return ""


def _parse_date(s: str):
    if not s:
        return None
    try:
        return parsedate_to_datetime(s)
    except Exception:
        pass
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def _is_recent(now: datetime, d, days: int = 7) -> bool:
    if d is None:
        return False
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return timedelta(0) <= (now - d) <= timedelta(days=days)


def collect_rss(now: datetime, status: list) -> list:
    items, cutoff = [], now - timedelta(days=7)
    for name, url, strict in RSS_FEEDS:
        try:
            raw = fetch(url)
            root = ET.fromstring(raw)
        except Exception as e:  # noqa: BLE001
            status.append(f"{name} RSS: FAILED {e}")
            continue
        entries = [el for el in root.iter() if _local(el.tag) in ("item", "entry")]
        kept = 0
        for el in entries:
            title = _child_text(el, ("title",), 160)
            link = _child_text(el, ("link",), 500)
            body = _child_text(el, ("description", "summary", "content"), 180)
            when = _parse_date(_child_text(el, ("pubdate", "published", "updated"), 60))
            if when is not None:
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
                if when < cutoff:
                    continue
            if not title or not link:
                continue
            if strict and not relevant(title, body):
                continue
            if not strict and not relevant(title, body):
                continue
            items.append({
                "title": title, "url": link, "source": name, "kind": "rss",
                "meta": "", "score": 0, "excerpt": body,
            })
            kept += 1
            if kept >= 5:
                break
        status.append(f"{name} RSS: ok ({kept})")
    return items


def collect_arxiv(status: list) -> list:
    url = ("http://export.arxiv.org/api/query?" + urllib.parse.urlencode({
        "search_query": "cat:cs.AI OR cat:cs.CL OR cat:cs.SE",
        "sortBy": "submittedDate", "sortOrder": "descending", "max_results": 8}))
    items = []
    try:
        root = ET.fromstring(fetch(url))
    except Exception as e:  # noqa: BLE001
        status.append(f"arXiv: FAILED {e}")
        return items
    status.append("arXiv: ok")
    for el in root.iter():
        if _local(el.tag) != "entry":
            continue
        title = _child_text(el, ("title",), 160)
        link = _child_text(el, ("link",), 500)
        body = _child_text(el, ("summary",), 180)
        abs_link = ""
        for c in el:
            if _local(c.tag) == "link" and c.get("title") == "pdf":
                abs_link = link
            elif _local(c.tag) == "link" and c.get("href") and not c.get("type"):
                abs_link = c.get("href")
        link = abs_link or link
        if title and link:
            items.append({"title": title, "url": link, "source": "arXiv",
                          "kind": "arxiv", "meta": "", "score": 0, "excerpt": body})
    return items


# ---------------------------------------------------------------- writers

SECTIONS = [
    ("signals", "Top signals (Hacker News)"),
    ("models", "New models & releases"),
    ("repos", "Repos to try"),
    ("awesome", "Awesome lists"),
    ("starred", "Your starred repos"),
    ("following", "From accounts you follow"),
    ("skills", "Skills, agents & workflows"),
    ("apps", "Apps & tools"),
    ("papers", "Papers worth a skim"),
    ("blogs", "From the blogs"),
]
SECTION_ICONS = {
    "signals": "📡", "models": "🧠", "repos": "📦", "awesome": "📚",
    "starred": "⭐", "following": "👥", "skills": "🤖",
    "apps": "🧩", "papers": "📄", "blogs": "📰",
}
SECTION_INTROS = {
    "signals": "What the community is talking about, ranked by points.",
    "models": "New releases and benchmark claims. Vendor numbers are vendor numbers.",
    "repos": "Fresh repos gaining stars fast. Skim the description, click through if it earns it.",
    "awesome": "Curated awesome lists that are still being maintained. Start here instead of searching from scratch.",
    "starred": "Repos you starred that moved recently. Patterns live in catalog/starred.md.",
    "following": "Recent pushes from people and orgs you follow on GitHub.",
    "skills": "Agent frameworks, MCP servers and workflows people are actually using.",
    "apps": "Finished tools you can install or try today.",
    "papers": "Worth a skim, not a slog. Abstracts only.",
    "blogs": "Notes and reporting from blogs worth following.",
}
CATALOG_FOR = {
    "repos": "catalog/repos.md",
    "awesome": "catalog/awesome.md",
    "skills": "catalog/skills-agents.md",
    "models": "catalog/models.md",
    "apps": "catalog/apps-tools.md",
}
CATALOG_LABEL = {"repos": "repos", "awesome": "awesome list",
                 "skills": "skills/agents/workflows",
                 "models": "models", "apps": "apps/tools"}


def display_excerpt(it: dict) -> str:
    """Short, readable summary line: capped, title duplication removed."""
    ex = clean(it.get("excerpt", ""), 160)
    title = it.get("title", "")
    if title and ex.lower().startswith(title.lower()):
        ex = ex[len(title):].lstrip(" .:-,")
        if ex:
            ex = ex[:1].upper() + ex[1:]
    return ex


def item_line(it: dict) -> str:
    meta = f" · {it['source']}" + (f" · {it['meta']}" if it.get("meta") else "")
    line = f"- **[{it['title']}]({it['url']})**{meta}"
    ex = display_excerpt(it)
    if ex:  # separated from the meta line by a blank line and a quote block
        line += f"\n\n  > {ex}"
    return line


def append_catalog(root: Path, rel: str, entries: list, date_s: str) -> int:
    if not entries:
        return 0
    path = root / rel
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    new = [e for e in entries if e[1] not in text]
    if not new:
        return 0
    block = f"\n### {date_s}\n\n" + "\n\n".join(
        f"- **[{t}]({u})** · {CATALOG_LABEL[section]}"
        + (f"\n\n  > {x}" if x else "")
        for section, u, t, x in new) + "\n"
    path.write_text(text.rstrip() + "\n" + block, encoding="utf-8")
    return len(new)


def append_backlog(root: Path, picks: list, date_s: str) -> int:
    path = root / "backlog" / "try-next.md"
    text = path.read_text(encoding="utf-8") if path.exists() else "# Try next\n"
    new = [p for p in picks if p["url"] not in text]
    if not new:
        return 0
    block = "".join(
        f"- [ ] **[{p['title']}]({p['url']})** · {display_excerpt(p) or p['meta']} (added {date_s})\n"
        for p in new)
    path.write_text(text.rstrip() + "\n" + block, encoding="utf-8")
    return len(new)


def update_following_catalog(root: Path, patterns: dict, items: list, date_s: str) -> None:
    if not patterns:
        return
    path = root / "catalog" / "following.md"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    topics = " · ".join(f"{t} ({n})" for t, n in patterns.get("topics", [])) or "none yet"
    langs = " · ".join(f"{t} ({n})" for t, n in patterns.get("languages", [])) or "none yet"
    block = (f"**Accounts followed:** {patterns.get('total', 0)} · "
             f"**Last checked:** {date_s}\n\n"
             f"**Split:** {patterns.get('users', 0)} users · "
             f"{patterns.get('organizations', 0)} organizations\n\n"
             f"**Recent relevant pushes (7d):** {patterns.get('recent_repos', 0)}\n\n"
             f"**Top topics in recent pushes:** {topics}\n\n"
             f"**Top languages in recent pushes:** {langs}")
    start, end = "<!-- PATTERNS:START -->", "<!-- PATTERNS:END -->"
    if start in text and end in text:
        pre, rest = text.split(start, 1)
        _, post = rest.split(end, 1)
        text = f"{pre}{start}\n{block}\n{end}{post}"
    elif text:
        text = text.rstrip() + f"\n\n{start}\n{block}\n{end}\n"
    else:
        text = (f"# 👥 Following\n\n"
                f"Accounts followed on GitHub, checked daily for new follows "
                f"and recent relevant pushes.\n\n"
                f"{start}\n{block}\n{end}\n")
    new = [i for i in items if i["url"] not in text]
    if new:
        text = text.rstrip() + f"\n\n### {date_s}\n\n" \
            + "\n\n".join(item_line(i) for i in new) + "\n"
    path.write_text(text, encoding="utf-8")


def update_starred_catalog(root: Path, patterns: dict, date_s: str) -> None:
    path = root / "catalog" / "starred.md"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    topics = " · ".join(f"{t} ({n})" for t, n in patterns.get("topics", [])) or "none yet"
    langs = " · ".join(f"{t} ({n})" for t, n in patterns.get("languages", [])) or "none yet"
    block = (f"**Public stars tracked:** {patterns.get('total', 0)} · "
             f"**Last checked:** {date_s}\n\n"
             f"**Top topics:** {topics}\n\n"
             f"**Top languages:** {langs}")
    start, end = "<!-- PATTERNS:START -->", "<!-- PATTERNS:END -->"
    if start in text and end in text:
        pre, rest = text.split(start, 1)
        _, post = rest.split(end, 1)
        text = f"{pre}{start}\n{block}\n{end}{post}"
    elif text:
        text = text.rstrip() + f"\n\n{start}\n{block}\n{end}\n"
    else:
        text = (f"# ⭐ Starred by {patterns.get('username', GITHUB_USER)}\n\n"
                f"Public stars checked daily for recent updates and patterns.\n\n"
                f"{start}\n{block}\n{end}\n")
    entries = patterns.get("newly", []) + patterns.get("updated", [])
    new = [i for i in entries if i["url"] not in text]
    if new:
        text = text.rstrip() + f"\n\n### {date_s}\n\n" \
            + "\n\n".join(item_line(i) for i in new) + "\n"
    path.write_text(text, encoding="utf-8")


def refresh_readme(root: Path, digest_rel: str, date_s: str, counts: dict) -> None:
    path = root / "README.md"
    if not path.exists():
        return
    text = path.read_text(encoding="utf-8")
    total = len(list((root / "digests").rglob("*.md"))) if (root / "digests").exists() else 0
    # Table, not blockquote lines: GitHub collapses consecutive ">"
    # lines into one paragraph, which turns these stats into a blob.
    body = ("| Stat | Value |\n"
            "|---|---|\n"
            f"| **Latest digest** | [{date_s}]({digest_rel}) |\n"
            f"| **Total digests** | {total} |\n"
            f"| **Catalogued** | {counts.get('repos', 0)} repos · "
            f"{counts.get('skills', 0)} skills/agents · "
            f"{counts.get('models', 0)} models · {counts.get('apps', 0)} apps/tools · "
            f"{counts.get('awesome', 0)} awesome lists |\n"
            f"| **Starred repos tracked** | {counts.get('starred', 0)} "
            f"(see [catalog/starred.md](catalog/starred.md)) |\n"
            f"| **Following tracked** | {counts.get('following', 0)} accounts |\n"
            f"| **Browse** | [repos](catalog/repos.md) · "
            f"[awesome lists](catalog/awesome.md) · "
            f"[skills & agents](catalog/skills-agents.md) · "
            f"[models](catalog/models.md) · [apps & tools](catalog/apps-tools.md) · "
            f"[starred](catalog/starred.md) · [following](catalog/following.md) · "
            f"[try-next backlog](backlog/try-next.md) |")
    start, end = "<!-- GENERATED:START -->", "<!-- GENERATED:END -->"
    if start in text and end in text:
        pre, rest = text.split(start, 1)
        _, post = rest.split(end, 1)
        text = f"{pre}{start}\n{body}\n{end}{post}"
    else:
        text = text.rstrip() + f"\n\n{start}\n{body}\n{end}\n"
    path.write_text(text, encoding="utf-8")


def write_week(root: Path, now: datetime) -> Path:
    iso_year, iso_week, _ = now.isocalendar()
    out = root / "weeks" / f"{iso_year}-W{iso_week:02d}.md"
    lines = [f"# 📅 Week {iso_week} of {iso_year}: AI Radar synthesis\n"]
    since = (now - timedelta(days=7)).date()
    collected = []
    if (root / "digests").exists():
        for f in sorted((root / "digests").rglob("*.md")):
            try:
                d = datetime.strptime(f.stem, "%Y-%m-%d").date()
            except ValueError:
                continue
            if d < since or d > now.date():
                continue
            section = ""
            for ln in f.read_text(encoding="utf-8").splitlines():
                if ln.startswith("## "):
                    section = re.sub(r"\s*\(\d+\)\s*$", "", ln[3:].strip())
                elif ln.startswith("- **[") or ln.startswith("- ["):
                    collected.append(f"- {d.isoformat()} · {section}: {ln[2:]}")
    lines.append(f"_Auto-generated from digests {since.isoformat()} → {now.date().isoformat()} "
                 f"({len(collected)} items)._\n")
    lines.extend(collected[:150])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", help="Override date YYYY-MM-DD (default: today Asia/Kolkata)")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--dry-run", action="store_true", help="Print digest, write nothing")
    args = ap.parse_args()

    root = Path(args.root)
    if args.date:
        now = datetime.strptime(args.date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        now = now.astimezone(ZoneInfo(TZ_NAME)) if ZoneInfo else now
    else:
        now = today_ist()
    date_s = now.date().isoformat()
    digest_rel = f"digests/{now.year:04d}/{now.month:02d}/{date_s}.md"
    digest_path = root / digest_rel

    if digest_path.exists() and not args.dry_run:
        print(f"already done: {digest_rel} exists, nothing to do")
        return 0

    seen_path = root / "seen.json"
    seen = {"urls": [], "titles": []}
    if seen_path.exists():
        try:
            seen = json.loads(seen_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    seen_urls = {canon_url(u) for u in seen.get("urls", [])}
    seen_titles = {t for t in seen.get("titles", [])}

    status: list = []
    token = os.environ.get("GITHUB_TOKEN", "")
    starred_items, patterns, snapshot, starred_total = collect_starred(
        now, token, status, root)
    following_items, fpatterns, fsnapshot, following_total = collect_following(
        now, token, status, root)
    raw = (collect_hn(now, status) + collect_github(now, token, status)
           + starred_items + following_items
           + collect_rss(now, status) + collect_arxiv(status))

    fresh, run_urls, run_titles = [], set(), set()
    for it in raw:
        if not it.get("title") or not it.get("url"):
            continue
        cu, tk = canon_url(it["url"]), title_key(it["title"])
        if cu in seen_urls or cu in run_urls or tk in seen_titles or tk in run_titles:
            continue
        run_urls.add(cu)
        run_titles.add(tk)
        it["section"] = classify(it["title"], it["url"], it["kind"])
        fresh.append(it)

    by_section = {k: [] for k, _ in SECTIONS}
    for it in fresh:
        by_section[it["section"]].append(it)
    by_section["signals"].sort(key=lambda x: -x.get("score", 0))
    by_section["repos"].sort(key=lambda x: -x.get("score", 0))
    by_section["awesome"].sort(key=lambda x: -x.get("score", 0))
    caps = {"signals": 6, "models": 8, "repos": 10, "awesome": 5, "starred": 8,
            "following": 8, "skills": 8, "apps": 6, "papers": 5, "blogs": 8}
    for k, cap in caps.items():
        by_section[k] = by_section[k][:cap]

    edition = ["📡 Signals", "🧠 Models", "📦 Repos", "📚 Awesome lists", "⭐ Your stars"]
    if by_section["following"]:
        edition.append("👥 Following")
    edition += ["🤖 Skills", "🧩 Apps", "📄 Papers", "📰 Blogs"]
    header = (f"# 📡 AI Radar: {now.strftime('%A')}, {now.day} {now.strftime('%B %Y')}\n\n"
              f"> **{len(fresh)} new items** · Generated {now.strftime('%H:%M')} {TZ_NAME} · {date_s}\n"
              f">\n"
              f"> **Sources:** Hacker News · GitHub · RSS blogs · arXiv\n"
              f">\n"
              f"> **In this edition:** {' · '.join(edition)}")
    parts = [header]
    for key, label in SECTIONS:
        items = by_section[key]
        if key == "following" and not items:
            continue  # checked daily, but only shown when there is activity
        parts.append(f"\n## {SECTION_ICONS.get(key, '•')} {label} ({len(items)})\n")
        intro = SECTION_INTROS.get(key)
        if intro:
            parts.append(f"_{intro}_\n")
        if items:
            parts.append("\n\n".join(item_line(i) for i in items))
        else:
            parts.append("_Nothing new today._")
    parts.append("\n## 🔍 Sources & gaps\n")
    parts.append("_What was checked for this edition, and what failed._\n")
    for s in status:
        head, sep, tail = s.partition(": ")
        label = f"**{head}:** {tail}" if sep else s
        parts.append(f"- {'⚠️' if 'FAILED' in s else '✅'} {label}")
    parts.append("\n---\n_Generated by `scripts/daily.py` · [Back to README](../../../README.md)_\n")
    digest = "\n".join(parts) + "\n"

    if args.dry_run:
        print(digest)
        print(f"[dry-run] {len(fresh)} fresh items; nothing written", file=sys.stderr)
        return 0

    digest_path.parent.mkdir(parents=True, exist_ok=True)
    digest_path.write_text(digest, encoding="utf-8")

    counts = {}
    for section, rel in CATALOG_FOR.items():
        entries = [(section, i["url"], i["title"], clean(i.get("excerpt", ""), 140))
                   for i in by_section[section]]
        n = append_catalog(root, rel, entries, date_s)
        p = root / rel
        counts[section] = (p.read_text(encoding="utf-8").count("](http") if p.exists() else 0)
        _ = n

    if snapshot:
        snap_path = root / "data" / "starred.json"
        snap_path.parent.mkdir(parents=True, exist_ok=True)
        snap_path.write_text(json.dumps(
            {"username": patterns.get("username", GITHUB_USER), "updated": date_s,
             "repos": snapshot}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        update_starred_catalog(root, patterns, date_s)
    counts["starred"] = starred_total

    if fsnapshot:
        fsnap_path = root / "data" / "following.json"
        fsnap_path.parent.mkdir(parents=True, exist_ok=True)
        fsnap_path.write_text(json.dumps(
            {"username": fpatterns.get("username", GITHUB_USER), "updated": date_s,
             "accounts": fsnapshot}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        update_following_catalog(root, fpatterns, following_items, date_s)
    counts["following"] = following_total

    picks = sorted(by_section["repos"], key=lambda x: -x.get("score", 0))[:3] \
        + by_section["skills"][:2]
    append_backlog(root, picks, date_s)

    seen["urls"] = sorted(seen_urls | run_urls)
    seen["titles"] = sorted(seen_titles | run_titles)
    seen_path.write_text(json.dumps(seen, indent=2) + "\n", encoding="utf-8")

    if now.weekday() == 6:  # Sunday: weekly synthesis
        write_week(root, now)

    refresh_readme(root, digest_rel, date_s, counts)
    print(f"wrote {digest_rel}: {len(fresh)} new items "
          f"({', '.join(f'{k}={len(v)}' for k, v in by_section.items() if v)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
