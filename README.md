# ai-radar

A daily radar for the AI world — new models, trending repos, agent skills
and workflows, and apps/tools worth trying — collected automatically every
day and committed to this repo. Built so the stream is useful, not filler:
every day's entry is a real, deduped, source-linked digest.

## How it works

- **Runs twice a day** via GitHub Actions (08:00 + 21:00 IST). The evening
  run is a safety net: if the morning run already committed, it does
  nothing. If the morning run failed, the evening run saves the streak.
- **Free sources only, no API keys:** Hacker News, GitHub Search, RSS
  blogs (OpenAI, Google DeepMind, Hugging Face, Simon Willison, The
  Decoder, Ars Technica AI) and arXiv. See [sources.md](sources.md).
- **Deduped forever:** every URL/title ever used is recorded in
  `seen.json`, so nothing repeats.
- **Stdlib-only collector:** [`scripts/daily.py`](scripts/daily.py) —
  no pip installs, no LLM summariser, nothing to break when a key expires.

## Layout

| Path | What |
|---|---|
| `digests/YYYY/MM/YYYY-MM-DD.md` | One digest per day |
| `catalog/repos.md` | GitHub repos worth a look |
| `catalog/skills-agents.md` | Skills, agents, MCP & workflows |
| `catalog/models.md` | Model releases & benchmarks |
| `catalog/apps-tools.md` | AI apps & tools |
| `backlog/try-next.md` | Ranked shortlist to actually try |
| `weeks/` | Sunday synthesis of the week's digests |
| `seen.json` | Dedupe database (URLs + titles already covered) |

## Run it manually

```bash
python3 scripts/daily.py --dry-run   # preview today's digest, write nothing
python3 scripts/daily.py             # generate + commit-ready files
```

## Adding a source

Add an entry to `RSS_FEEDS` in `scripts/daily.py` (any RSS/Atom feed works),
or extend one of the `collect_*` functions. Keep it free and keyless.

<!-- GENERATED:START -->
**Last digest:** [2026-12-14](digests/2026/12/2026-12-14.md) · **Total digests:** 1 · **Catalogued:** 8 repos · 3 skills/agents · 8 models · 0 apps/tools

Latest catalogs: [repos](catalog/repos.md) · [skills & agents](catalog/skills-agents.md) · [models](catalog/models.md) · [apps & tools](catalog/apps-tools.md) · [try-next backlog](backlog/try-next.md)
<!-- GENERATED:END -->
