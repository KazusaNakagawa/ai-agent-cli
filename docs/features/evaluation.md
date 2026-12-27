# Briefing Evaluation

A separate pipeline scores past briefings to measure how well their views held up. It extracts
macro, theme-level views from each briefing, has an LLM judge them against *later* briefings,
and aggregates hit rates into an HTML scorecard. LLM calls go through the same `claude` CLI path
(subscription auth) — no extra API key required.

> **The reliability of these verdicts has not been established.** They are an LLM's reading of
> later LLM-written briefings, not checked against human judgment or market prices. Treat hit
> rates as a rough indication only; the report says so at the top.

## Usage

```bash
# 1. Extract structured themes from briefings (all dates; already-extracted ones are skipped)
apps/python/bin/evaluate.sh extract
apps/python/bin/evaluate.sh extract 2026-06-15   # single date

# 2. Score themes whose verification window is covered by later briefings
apps/python/bin/evaluate.sh score

# 3. Build the aggregate report
apps/python/bin/evaluate.sh report
```

## Outputs

All under git-ignored `output/`:

| Path | Content |
|---|---|
| `output/eval/claims/<date>.json` | Extracted themes (`direction`, `targets`, `horizon_days`, `type`) |
| `output/eval/scores/<date>.json` | Verdicts (`hit` / `miss` / `partial` / `unresolved`) |
| `output/eval/report.html` | Latest HTML scorecard (hit rate by type / sector / time), overwritten on each run |
| `output/eval/reports/report_<date>.html` | Copy of the scorecard kept per run date |

`score` judges a theme only after its window `(date, date + horizon_days]` has closed; until then it has no entry in the scores file. A closed window with no briefing in it is `unresolved`. Re-running `score` only re-evaluates `unresolved` entries and never overwrites finalized verdicts.

Design notes: [docs/superpowers/specs/2026-06-17-briefing-eval-foundation-design.md](../superpowers/specs/2026-06-17-briefing-eval-foundation-design.md).
