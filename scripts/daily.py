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
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return (text[: limit - 1] + "…") if len(text) > limit else text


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


def fetch(url: str, token: str = "") -> bytes:
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "application/json, application/xml, text/xml, */*"})
    if token and "api.github.com" in url:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read()


def fetch_json(url: str, token: str = ""):
    return json.loads(fetch(url, token).decode("utf-8", "replace"))


def classify(title: str, url: str, source_kind: str) -> str:
    t = (title + " " + url).lower()
    if source_kind == "github":
        return "repos"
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
                "excerpt": clean(h.get("story_text") or "", 180),
            })
    return items


def collect_github(now: datetime, token: str, status: list) -> list:
    items = []
    d7 = (now - timedelta(days=7)).date().isoformat()
    d30 = (now - timedelta(days=30)).date().isoformat()
    queries = [
        f"topic:ai-agent created:>{d7}",
        f"topic:mcp created:>{d30} stars:>5",
        f"topic:llm created:>{d7} stars:>20",
        f"ai-agents created:>{d7} stars:>50",
    ]
    for q in queries:
        url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(
            {"q": q, "sort": "stars", "order": "desc", "per_page": 8})
        try:
            data = fetch_json(url, token)
        except Exception as e:  # noqa: BLE001
            status.append(f"GitHub ({q}): FAILED {e}")
            continue
        status.append(f"GitHub ({q}): ok")
        for r in data.get("items", []):
            items.append({
                "title": clean(r.get("full_name") or "", 120),
                "url": r.get("html_url") or "",
                "source": "GitHub", "kind": "github",
                "meta": f"★ {r.get('stargazers_count', 0):,} · {r.get('language') or 'n/a'}",
                "score": r.get("stargazers_count", 0),
                "excerpt": clean(r.get("description") or "", 180),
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
        desc = clean(dm.group(1), 180) if dm else ""
        if not relevant(name, desc):
            continue
        sm = re.search(r"([\d,]+)\s+stars (today|this week)", clean(block, 100000))
        items.append({
            "title": name, "url": f"https://github.com/{name}",
            "source": "GitHub Trending", "kind": "github",
            "meta": (f"{sm.group(1)} stars {sm.group(2)}" if sm else "trending this week"),
            "score": int(sm.group(1).replace(",", "")) if sm else 0,
            "excerpt": desc,
        })
        if len(items) >= 8:
            break
    return items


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
            body = _child_text(el, ("description", "summary", "content"), 300)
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
        body = _child_text(el, ("summary",), 220)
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
    ("skills", "Skills, agents & workflows"),
    ("apps", "Apps & tools"),
    ("papers", "Papers worth a skim"),
    ("blogs", "From the blogs"),
]
CATALOG_FOR = {
    "repos": "catalog/repos.md",
    "skills": "catalog/skills-agents.md",
    "models": "catalog/models.md",
    "apps": "catalog/apps-tools.md",
}
CATALOG_LABEL = {"repos": "repos", "skills": "skills/agents/workflows",
                 "models": "models", "apps": "apps/tools"}


def item_line(it: dict) -> str:
    meta = f" — {it['source']}" + (f" · {it['meta']}" if it.get("meta") else "")
    line = f"- [{it['title']}]({it['url']}){meta}"
    if it.get("excerpt"):
        line += f"\n  {it['excerpt']}"
    return line


def append_catalog(root: Path, rel: str, entries: list, date_s: str) -> int:
    if not entries:
        return 0
    path = root / rel
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    new = [e for e in entries if e[1] not in text]
    if not new:
        return 0
    block = f"\n### {date_s}\n" + "\n".join(
        f"- [{t}]({u}) — {CATALOG_LABEL[section]}" + (f": {x}" if x else "")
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
        f"- [ ] [{p['title']}]({p['url']}) — {p['excerpt'] or p['meta']} (added {date_s})\n"
        for p in new)
    path.write_text(text.rstrip() + "\n" + block, encoding="utf-8")
    return len(new)


def refresh_readme(root: Path, digest_rel: str, date_s: str, counts: dict) -> None:
    path = root / "README.md"
    if not path.exists():
        return
    text = path.read_text(encoding="utf-8")
    total = len(list((root / "digests").rglob("*.md"))) if (root / "digests").exists() else 0
    body = (f"**Last digest:** [{date_s}]({digest_rel}) · "
            f"**Total digests:** {total} · "
            f"**Catalogued:** {counts.get('repos', 0)} repos · "
            f"{counts.get('skills', 0)} skills/agents · "
            f"{counts.get('models', 0)} models · {counts.get('apps', 0)} apps/tools\n\n"
            f"Latest catalogs: [repos](catalog/repos.md) · "
            f"[skills & agents](catalog/skills-agents.md) · "
            f"[models](catalog/models.md) · [apps & tools](catalog/apps-tools.md) · "
            f"[try-next backlog](backlog/try-next.md)")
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
    lines = [f"# Week {iso_week} of {iso_year} — ai-radar synthesis\n"]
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
                    section = ln[3:].strip()
                elif ln.startswith("- ["):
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
    raw = (collect_hn(now, status) + collect_github(now, token, status)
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
    caps = {"signals": 6, "models": 8, "repos": 10, "skills": 8,
            "apps": 6, "papers": 5, "blogs": 8}
    for k, cap in caps.items():
        by_section[k] = by_section[k][:cap]

    header = (f"# ai-radar — {date_s}\n\n"
              f"_Generated {now.strftime('%Y-%m-%d %H:%M')} {TZ_NAME} · "
              f"{len(fresh)} new items · sources: Hacker News, GitHub, RSS blogs, arXiv_\n")
    parts = [header]
    for key, label in SECTIONS:
        items = by_section[key]
        parts.append(f"\n## {label}\n")
        if items:
            parts.extend(item_line(i) for i in items)
        else:
            parts.append("_Nothing new passed the filters today._")
    parts.append("\n## Sources & gaps\n")
    parts.extend(f"- {s}" for s in status)
    parts.append("\n---\n_Generated by `scripts/daily.py` · part of [ai-radar](../README.md)_\n")
    digest = "\n".join(parts) + "\n"

    if args.dry_run:
        print(digest)
        print(f"[dry-run] {len(fresh)} fresh items; nothing written", file=sys.stderr)
        return 0

    digest_path.parent.mkdir(parents=True, exist_ok=True)
    digest_path.write_text(digest, encoding="utf-8")

    counts = {}
    for section, rel in CATALOG_FOR.items():
        entries = [(section, i["url"], i["title"], i.get("excerpt", "")[:140])
                   for i in by_section[section]]
        n = append_catalog(root, rel, entries, date_s)
        p = root / rel
        counts[section] = (p.read_text(encoding="utf-8").count("](http") if p.exists() else 0)
        _ = n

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
