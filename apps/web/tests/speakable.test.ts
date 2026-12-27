import { describe, expect, it } from "vitest"

import { SentenceSplitter, toSpeakable } from "@/lib/voice/speakable"

function feed(chunks: string[]): string[] {
  const s = new SentenceSplitter()
  const out: string[] = []
  for (const c of chunks) out.push(...s.push(c))
  out.push(...s.flush())
  return out
}

describe("toSpeakable", () => {
  it("drops markdown markers and keeps the words", () => {
    expect(toSpeakable("## **結論**: `PLTR` は *強い*")).toBe("結論: PLTR は 強い")
  })

  it("keeps a link's text and drops its URL", () => {
    expect(toSpeakable("詳しくは[こちら](https://example.com)を参照")).toBe("詳しくはこちらを参照")
  })

  it("drops images, bare URLs and HTML tags", () => {
    expect(toSpeakable("![図](a.png)見て <br> https://example.com/x 以上")).toBe("見て 以上")
  })

  it("leaves no tag behind when tags are nested", () => {
    expect(toSpeakable("<<b>script>本文")).not.toContain("<")
  })

  it("strips list and quote markers at the start", () => {
    expect(toSpeakable("- 項目")).toBe("項目")
    expect(toSpeakable("1. 項目")).toBe("項目")
    expect(toSpeakable("> 引用")).toBe("引用")
  })

  it("reads a table row as comma-separated cells", () => {
    expect(toSpeakable("| 銘柄 | 価格 |")).toBe("銘柄、価格")
  })

  it("returns empty for a table separator row and blank input", () => {
    expect(toSpeakable("|---|:---:|")).toBe("")
    expect(toSpeakable("   ")).toBe("")
    expect(toSpeakable("")).toBe("")
  })
})

describe("SentenceSplitter", () => {
  it("emits each sentence as soon as its terminator arrives", () => {
    const s = new SentenceSplitter()
    expect(s.push("こんにちは。今日")).toEqual(["こんにちは。"])
    expect(s.push("は晴れ！明日")).toEqual(["今日は晴れ！"])
    expect(s.flush()).toEqual(["明日"])
  })

  it("splits on newlines and ASCII ?! too", () => {
    expect(feed(["見出し\n本文です? はい!"])).toEqual(["見出し", "本文です?", "はい!"])
  })

  it("handles a terminator split across chunks", () => {
    expect(feed(["一文目", "。", "二文目"])).toEqual(["一文目。", "二文目"])
  })

  it("drops fenced code blocks entirely, even when streamed in pieces", () => {
    expect(feed(["前。\n``", "`py\nprint('a。')\n", "```\n後。"])).toEqual(["前。", "後。"])
  })

  it("does not speak a code fence opened mid-stream before its newline", () => {
    const s = new SentenceSplitter()
    expect(s.push("```")).toEqual([])
    expect(s.push("ts\nconst a = 1。\n")).toEqual([])
    expect(s.push("```\n")).toEqual([])
    expect(s.flush()).toEqual([])
  })

  it("strips markdown from each emitted sentence and skips empty ones", () => {
    expect(feed(["| 銘柄 | 価格 |\n|---|---|\n| A | 1 |\n"])).toEqual(["銘柄、価格", "A、1"])
  })

  it("keeps list-marker stripping on the first sentence of a line only", () => {
    expect(feed(["- 一つ目。二つ目。\n"])).toEqual(["一つ目。", "二つ目。"])
  })

  it("flush on an empty splitter returns nothing and resets state", () => {
    const s = new SentenceSplitter()
    expect(s.flush()).toEqual([])
    s.push("```\n途中")
    expect(s.flush()).toEqual([])
    expect(s.push("新しい。")).toEqual(["新しい。"])
  })
})
