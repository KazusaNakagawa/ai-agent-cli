---
name: cleanup
description: Use when the user asks to clean up this repository's unneeded, intermediate, cache or old output files ("掃除して", "不要ファイルを削除", "output を整理", "容量を減らして").
---

# cleanup

1. Run `bin/cleanup.sh` (dry run) from the repo root and read the list.
2. If the user asked to clean up, run `bin/cleanup.sh --apply`. If they only asked
   whether something can go, report the list and stop.
3. Report what was freed and anything skipped, in Japanese.

Everything the script deletes can be rebuilt, except old charts and partial
outputs, which nothing reads. Do not delete anything else without asking: show
the path, size and whether a copy exists, and wait for a yes.

- **Briefings:** deletable only after `bin/archive.sh --month YYYY-MM` and a
  check that the zip matches the originals and the Drive copy. Deleting them
  removes them from the web search.
- **Keep:** `journal`, `money`, research notes, `config`, `input`, virtualenvs,
  `node_modules`, `.chroma_db`.
- **A new kind of junk file:** find what writes it and fix that first. Add it to
  `apps/python/src/cleanup.py` only if it will keep appearing.
