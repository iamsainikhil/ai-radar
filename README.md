# 📡 AI Radar

> A daily digest of what is happening in AI: new models, trending repos,
> agent skills and workflows, and apps worth trying. Collected
> automatically from free public sources and saved here as a browsable
> archive. Every item is deduped and linked to its source.

## How it works

- **Schedule:** runs twice a day via GitHub Actions (08:00 and 21:00 IST).
  The second run only acts if the first one missed or was delayed.
- **Sources:** Hacker News, GitHub Search, RSS blogs (OpenAI, Hugging
  Face, Simon Willison, The Decoder, Ars Technica AI) and arXiv. No API
  keys needed. Details in [sources.md](sources.md).
- **Awesome lists:** GitHub search also looks for maintained `awesome-*`
  lists, collected in their own section each day.
- **Your starred repos:** public stars are checked daily for newly
  starred and recently updated repos, plus topic and language patterns.
  See [catalog/starred.md](catalog/starred.md).
- **Accounts you follow:** followed accounts are also checked daily for
  new follows and recent relevant pushes. The section only appears in a
  digest when something happened. See [catalog/following.md](catalog/following.md).
- **Dedupe:** every URL and title ever used is recorded in `seen.json`,
  so nothing repeats.
- **Collector:** [`scripts/daily.py`](scripts/daily.py) uses only the
  Python standard library. No pip installs, no LLM summariser, nothing
  tied to an API key expiring.

## Browse the archive

| Path | What you will find |
|---|---|
| `digests/YYYY/MM/YYYY-MM-DD.md` | One digest per day |
| `catalog/repos.md` | GitHub repos worth a look |
| `catalog/awesome.md` | Maintained `awesome-*` lists |
| `catalog/starred.md` | Your stars: recent updates and patterns |
| `catalog/following.md` | Accounts you follow: new follows and recent pushes |
| `catalog/skills-agents.md` | Skills, agents, MCP and workflows |
| `catalog/models.md` | Model releases and benchmarks |
| `catalog/apps-tools.md` | AI apps and tools |
| `backlog/try-next.md` | Shortlist of things to actually try |
| `weeks/` | Sunday synthesis of the week's digests |
| `seen.json` | Dedupe database (URLs and titles already covered) |
| `data/starred.json` | Starred repos snapshot used to spot updates |
| `data/following.json` | Followed accounts snapshot used to spot new follows |

## Run it manually

```bash
python3 scripts/daily.py --dry-run   # preview today's digest, write nothing
python3 scripts/daily.py             # generate today's digest files
```

## Adding a source

Add an entry to `RSS_FEEDS` in `scripts/daily.py` (any RSS or Atom feed
works), or extend one of the `collect_*` functions. Keep it free and
keyless.

<!-- GENERATED:START -->
| Stat | Value |
|---|---|
| **Latest digest** | [2026-12-14](digests/2026/12/2026-12-14.md) |
| **Total digests** | 1 |
| **Catalogued** | 8 repos · 3 skills/agents · 8 models · 0 apps/tools · 0 awesome lists |
| **Starred repos tracked** | see [catalog/starred.md](catalog/starred.md) |
| **Following tracked** | see [catalog/following.md](catalog/following.md) |
| **Browse** | [repos](catalog/repos.md) · [awesome lists](catalog/awesome.md) · [skills & agents](catalog/skills-agents.md) · [models](catalog/models.md) · [apps & tools](catalog/apps-tools.md) · [starred](catalog/starred.md) · [following](catalog/following.md) · [try-next backlog](backlog/try-next.md) |
<!-- GENERATED:END -->
