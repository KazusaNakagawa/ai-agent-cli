import { act, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { TOOLTIP_DELAY_MS, TooltipLayer } from "@/components/ui/TooltipLayer"

function setup() {
  return render(
    <>
      <TooltipLayer />
      <button data-tip={"Dec 6\nclaude: 1.2"}>
        <span data-testid="inner">icon</span>
      </button>
      <span data-testid="plain">no tip</span>
      <span data-tip="" data-testid="empty">empty</span>
    </>,
  )
}

describe("TooltipLayer", () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it("shows the data-tip text after a short delay, not before", () => {
    setup()
    fireEvent.pointerOver(screen.getByTestId("inner"))
    act(() => vi.advanceTimersByTime(TOOLTIP_DELAY_MS - 1))
    expect(screen.queryByRole("tooltip")).toBeNull()
    act(() => vi.advanceTimersByTime(1))
    expect(screen.getByRole("tooltip")).toHaveTextContent("Dec 6 claude: 1.2")
  })

  it("is quicker than the native title delay", () => {
    expect(TOOLTIP_DELAY_MS).toBeLessThanOrEqual(200)
  })

  it("hides when the pointer moves to an element without a tip", () => {
    setup()
    fireEvent.pointerOver(screen.getByRole("button"))
    act(() => vi.advanceTimersByTime(TOOLTIP_DELAY_MS))
    fireEvent.pointerOver(screen.getByTestId("plain"))
    expect(screen.queryByRole("tooltip")).toBeNull()
  })

  it("never shows when the pointer leaves before the delay", () => {
    setup()
    fireEvent.pointerOver(screen.getByRole("button"))
    fireEvent.pointerOver(screen.getByTestId("plain"))
    act(() => vi.advanceTimersByTime(TOOLTIP_DELAY_MS * 2))
    expect(screen.queryByRole("tooltip")).toBeNull()
  })

  it("ignores an empty data-tip", () => {
    setup()
    fireEvent.pointerOver(screen.getByTestId("empty"))
    act(() => vi.advanceTimersByTime(TOOLTIP_DELAY_MS))
    expect(screen.queryByRole("tooltip")).toBeNull()
  })

  it("shows on keyboard focus and hides on blur, scroll and click", () => {
    setup()
    const button = screen.getByRole("button")
    fireEvent.focusIn(button)
    act(() => vi.advanceTimersByTime(TOOLTIP_DELAY_MS))
    expect(screen.getByRole("tooltip")).toBeInTheDocument()
    fireEvent.focusOut(button)
    expect(screen.queryByRole("tooltip")).toBeNull()

    for (const dismiss of [
      () => fireEvent.scroll(window),
      () => fireEvent.pointerDown(button),
    ]) {
      fireEvent.pointerOver(button)
      act(() => vi.advanceTimersByTime(TOOLTIP_DELAY_MS))
      expect(screen.getByRole("tooltip")).toBeInTheDocument()
      dismiss()
      expect(screen.queryByRole("tooltip")).toBeNull()
    }
  })
})
