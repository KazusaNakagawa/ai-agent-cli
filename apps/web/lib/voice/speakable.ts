// Turns a streamed markdown answer into plain sentences for text-to-speech.

const SENTENCE_RE = /[^。！？!?]*[。！？!?]+/g
const FENCE = "```"

// Repeats until nothing changes, so removing one tag cannot leave another
// behind (CodeQL js/incomplete-multi-character-sanitization).
function stripTags(text: string): string {
  let out = text
  let previous: string
  do {
    previous = out
    out = out.replace(/<[^>]+>/g, "")
  } while (out !== previous)
  return out
}

/** Plain text a voice can read: markdown syntax, URLs and tags removed. */
export function toSpeakable(text: string): string {
  let s = text
  // A table's header separator row (|---|:---:|) carries no words.
  if (/^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$/.test(s) && s.includes("|")) return ""
  s = stripTags(
    s
      .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
      .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/https?:\/\/\S+/g, ""),
  )
    .replace(/^\s*#{1,6}\s+/, "")
    .replace(/^\s*>\s?/, "")
    .replace(/^\s*(?:[-*+]|\d+[.)])\s+/, "")
  if (s.includes("|")) {
    s = s
      .split("|")
      .map((cell) => cell.trim())
      .filter(Boolean)
      .join("、")
  }
  return s
    .replace(/\*\*|__|~~|`|\*/g, "")
    .replace(/\s+/g, " ")
    .trim()
}

function couldBeFence(line: string): boolean {
  const t = line.trimStart()
  return t.length < FENCE.length ? FENCE.startsWith(t) : t.startsWith(FENCE)
}

/**
 * Collects streamed text and hands back each sentence once it is complete, so
 * speech can start before the whole answer has arrived. Fenced code blocks are
 * never spoken.
 */
export class SentenceSplitter {
  private buf = ""
  // Whether `buf` starts at the beginning of a line (fence detection needs it).
  private atLineStart = true
  private inFence = false

  push(chunk: string): string[] {
    this.buf += chunk
    const out: string[] = []
    for (;;) {
      const nl = this.buf.indexOf("\n")
      if (nl < 0) break
      const line = this.buf.slice(0, nl)
      this.buf = this.buf.slice(nl + 1)
      out.push(...this.completeLine(line))
      this.atLineStart = true
    }
    // The unfinished line: speak its complete sentences now, unless it may yet
    // turn out to open or close a code fence.
    if (this.inFence || (this.atLineStart && couldBeFence(this.buf))) return out
    let consumed = 0
    for (const m of this.buf.matchAll(SENTENCE_RE)) {
      const text = toSpeakable(m[0])
      if (text) out.push(text)
      consumed = m.index + m[0].length
    }
    if (consumed > 0) {
      this.buf = this.buf.slice(consumed)
      this.atLineStart = false
    }
    return out
  }

  /** Returns whatever is left and resets for the next answer. */
  flush(): string[] {
    const out = this.buf ? this.completeLine(this.buf) : []
    this.buf = ""
    this.atLineStart = true
    this.inFence = false
    return out
  }

  private completeLine(line: string): string[] {
    if (this.atLineStart && line.trimStart().startsWith(FENCE)) {
      this.inFence = !this.inFence
      return []
    }
    if (this.inFence) return []
    const out: string[] = []
    let consumed = 0
    for (const m of line.matchAll(SENTENCE_RE)) {
      const text = toSpeakable(m[0])
      if (text) out.push(text)
      consumed = m.index + m[0].length
    }
    const rest = toSpeakable(line.slice(consumed))
    if (rest) out.push(rest)
    return out
  }
}
