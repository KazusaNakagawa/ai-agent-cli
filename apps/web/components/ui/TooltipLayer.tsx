"use client"

import { useEffect, useLayoutEffect, useRef, useState } from "react"

// Native `title` tooltips wait about a second before showing, and the delay is
// set by the OS/browser, not the page. Elements opt into this faster one with
// `data-tip`. Disabled controls keep `title`: they may get no pointer events.
export const TOOLTIP_DELAY_MS = 150

const GAP_PX = 6
const EDGE_PX = 8

type Tip = { text: string; anchor: DOMRect }

/** One tooltip for the whole app, driven by `[data-tip]` under the pointer or focus. */
export function TooltipLayer() {
  const [tip, setTip] = useState<Tip | null>(null)
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    let current: HTMLElement | null = null
    // Keeps the shown text in step with the anchor's data-tip: a toggle
    // re-renders its tip after the tooltip was armed on focus (#721).
    let observer: MutationObserver | null = null

    const hide = () => {
      clearTimeout(timer)
      observer?.disconnect()
      observer = null
      current = null
      setTip(null)
    }
    const target = (e: Event) => {
      const node = e.target
      return node instanceof Element ? node.closest<HTMLElement>("[data-tip]") : null
    }
    const enter = (e: Event) => {
      const el = target(e)
      if (el === current) return
      hide()
      if (!el || !el.dataset.tip) return
      current = el
      observer = new MutationObserver(() => {
        const text = el.dataset.tip
        if (!text) {
          hide()
          return
        }
        setTip((prev) => (prev ? { ...prev, text } : prev))
      })
      observer.observe(el, { attributes: true, attributeFilter: ["data-tip"] })
      // Read the text when the delay ends, not when it started.
      timer = setTimeout(() => {
        const text = el.dataset.tip
        if (text) setTip({ text, anchor: el.getBoundingClientRect() })
      }, TOOLTIP_DELAY_MS)
    }
    const leaveWindow = (e: MouseEvent) => {
      if (!e.relatedTarget) hide()
    }

    document.addEventListener("pointerover", enter)
    document.addEventListener("focusin", enter)
    document.addEventListener("focusout", hide)
    document.addEventListener("pointerdown", hide)
    document.addEventListener("mouseout", leaveWindow)
    window.addEventListener("scroll", hide, true)
    return () => {
      clearTimeout(timer)
      observer?.disconnect()
      document.removeEventListener("pointerover", enter)
      document.removeEventListener("focusin", enter)
      document.removeEventListener("focusout", hide)
      document.removeEventListener("pointerdown", hide)
      document.removeEventListener("mouseout", leaveWindow)
      window.removeEventListener("scroll", hide, true)
    }
  }, [])

  // Place below the anchor, centred, then keep it inside the viewport: the
  // Docker badge sits at the right edge and chart bars near the bottom.
  useLayoutEffect(() => {
    if (!tip || !ref.current) {
      setPos(null)
      return
    }
    const { width, height } = ref.current.getBoundingClientRect()
    const { anchor } = tip
    let left = anchor.left + anchor.width / 2 - width / 2
    left = Math.max(EDGE_PX, Math.min(left, window.innerWidth - width - EDGE_PX))
    let top = anchor.bottom + GAP_PX
    if (top + height > window.innerHeight - EDGE_PX) top = anchor.top - height - GAP_PX
    setPos({ left, top: Math.max(EDGE_PX, top) })
  }, [tip])

  if (!tip) return null
  return (
    <div
      ref={ref}
      role="tooltip"
      className="pointer-events-none fixed z-[100] max-w-xs whitespace-pre-line rounded-md border bg-popover px-2 py-1 text-xs text-popover-foreground shadow-md"
      style={pos ? { left: pos.left, top: pos.top } : { left: 0, top: 0, visibility: "hidden" }}
    >
      {tip.text}
    </div>
  )
}
