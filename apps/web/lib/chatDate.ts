import type { BriefingFile } from "@/lib/briefing-types"

// The chat API reads `briefing_<date>.md` only; weekly recaps, local notes and
// numbered variants cannot be the target of a question.
function isDailyBriefing(file: BriefingFile): boolean {
  return file.name === `briefing_${file.date}.md`
}

/**
 * Date of the briefing a question is about: the one open in the document pane,
 * else the newest daily one (`files` is newest first). Undefined while the list
 * is loading or holds no daily briefing, so the caller can fall back to today.
 *
 * The browser's own date is not used when a briefing exists: the server names
 * files by its clock, which may be in another time zone (#635).
 */
export function chatTargetDate(
  selected: BriefingFile | null,
  files: BriefingFile[] | null,
): string | undefined {
  if (selected && isDailyBriefing(selected)) return selected.date
  return files?.find(isDailyBriefing)?.date
}
