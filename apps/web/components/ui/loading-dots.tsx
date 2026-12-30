"use client"
import type { HTMLAttributes } from "react"

import { useT } from "@/components/I18nProvider"

import { cn } from "@/lib/utils"

type Props = HTMLAttributes<HTMLSpanElement> & {
  label?: string
}

// Three bouncing dots used to signal "AI is thinking" / "job is running".
// `label` is announced to screen readers and shown next to the dots when
// passed; pass an empty string to render dots only.
export function LoadingDots({ label: given, className, ...rest }: Props) {
  const t = useT()
  const label = given ?? t("ui.thinking")
  return (
    <span
      role="status"
      aria-label={label || t("ui.loading")}
      className={cn("inline-flex items-center gap-1.5 text-current", className)}
      {...rest}
    >
      {label && (
        <span className="text-xs text-muted-foreground">{label}</span>
      )}
      <span className="inline-flex items-end gap-1">
        <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-current opacity-70 [animation-delay:-0.3s]" />
        <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-current opacity-70 [animation-delay:-0.15s]" />
        <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-current opacity-70" />
      </span>
    </span>
  )
}
