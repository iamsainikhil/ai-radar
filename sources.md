# 🔍 Sources

All free, no API keys. Each source is fetched independently. If one is
down, the run continues and the failure is noted in that day's digest
under "Sources & gaps".

| Source | Endpoint | Used for |
|---|---|---|
| Hacker News | `hn.algolia.com/api/v1/search_by_date` | Top signals (last 48h, by points), queries: AI agent, LLM, Claude, MCP, OpenAI, coding agent |
| GitHub Search | `api.github.com/search/repositories` | New repos by topic (`ai-agent`, `mcp`, `llm`), sorted by stars |
| Awesome lists | GitHub Search: `in:name awesome`, stars > 200, pushed in last 30d | Maintained `awesome-*` lists (relevance filtered) |
| Your starred repos | `api.github.com/users/iamsainikhil/starred` | Newly starred / recently updated repos, topic and language patterns |
| Accounts you follow | `api.github.com/users/iamsainikhil/following` plus each account's repos | Newly followed accounts and their recent relevant pushes |
| OpenAI Blog | `openai.com/news/rss.xml` | Model/product releases |
| ~~Google DeepMind Blog~~ | `deepmind.google/blog/rss.xml` | **Not used:** works locally but blocked from GitHub Actions runners (returns HTML). Anthropic likewise publishes no public RSS feed (checked 2026-12-14) |
| Hugging Face Blog | `huggingface.co/blog/feed.xml` | Models, papers, tools |
| Simon Willison | `simonwillison.net/atom/everything/` | Builder-focused AI notes (keyword-filtered) |
| The Decoder | `the-decoder.com/feed/` | AI news (keyword-filtered) |
| Ars Technica AI | `arstechnica.com/ai/feed/` | AI news (keyword-filtered) |
| arXiv | `export.arxiv.org/api/query` | cs.AI / cs.CL / cs.SE papers, newest first |

## Notes

- GitHub Search works unauthenticated but is rate-limited (10 req/min).
  In GitHub Actions a `GITHUB_TOKEN` is passed automatically, which
  raises the limits. Locally it also works without one.
- RSS items older than 7 days (when a date is parseable) are skipped.
- Items are deduped by canonical URL and normalised title against
  `seen.json`, then classified into sections by keyword heuristics in
  `scripts/daily.py` (`classify()`).
