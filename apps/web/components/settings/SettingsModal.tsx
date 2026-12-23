"use client"
import {
  ChartLine,
  FileCog,
  Globe,
  KeyRound,
  Mail,
  Package,
  Palette,
  RotateCcw,
  Settings,
  type LucideIcon,
} from "lucide-react"
import { useState } from "react"

import { useT } from "@/components/I18nProvider"
import { AppearancePanel } from "@/components/AppearancePanel"
import { ConfigFilePanel } from "@/components/ConfigFilePanel"
import { OutputExportPanel } from "@/components/OutputExportPanel"
import { ResizeHandle } from "@/components/ResizeHandle"
import { UsageDashboard } from "@/components/screens/UsageDashboard"
import { AuthPanel } from "@/components/settings/AuthPanel"
import { CredentialsPanel } from "@/components/settings/CredentialsPanel"
import { RegionPanel } from "@/components/settings/RegionPanel"
import { SetupPanel } from "@/components/settings/SetupPanel"
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import type { MessageKey } from "@/lib/i18n/messages/en"
import { useResizable } from "@/lib/hooks/useResizable"
import { cn } from "@/lib/utils"

type Section = {
  key: string
  label: MessageKey
  icon: LucideIcon
  render: () => React.ReactNode
}

const SECTIONS: Section[] = [
  { key: "usage", label: "settings.usage", icon: ChartLine, render: () => <UsageDashboard /> },
  { key: "appearance", label: "settings.appearance", icon: Palette, render: () => <AppearancePanel /> },
  { key: "region", label: "settings.region", icon: Globe, render: () => <RegionPanel /> },
  { key: "config-file", label: "settings.configFile", icon: FileCog, render: () => <ConfigFilePanel /> },
  { key: "export", label: "settings.export", icon: Package, render: () => <OutputExportPanel /> },
  { key: "credentials", label: "settings.credentials", icon: Mail, render: () => <CredentialsPanel /> },
  { key: "auth", label: "settings.auth", icon: KeyRound, render: () => <AuthPanel /> },
  { key: "setup", label: "settings.setup", icon: RotateCcw, render: () => <SetupPanel /> },
]

export function SettingsModal() {
  const t = useT()
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState<string>(SECTIONS[0].key)
  const current = SECTIONS.find((s) => s.key === active) ?? SECTIONS[0]

  const { width: navWidth, startResize } = useResizable({
    storageKey: "ai-agent:settings-nav-width:v1",
    defaultWidth: 192, // matches the previous fixed w-48
    minWidth: 140,
    maxWidth: 480,
  })

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        // Always default to the first section each time the modal opens.
        if (next) setActive(SECTIONS[0].key)
      }}
    >
      <DialogTrigger asChild>
        <button
          type="button"
          data-testid="config-toggle"
          data-sidebar-row
          title={t("settings.config")}
          aria-label={t("settings.config")}
          className="flex w-full items-center gap-2 rounded-md px-2 py-2 text-base font-semibold transition-colors hover:bg-accent/50"
        >
          <Settings aria-hidden className="h-4 w-4 shrink-0" />
          <span data-sidebar-label>{t("settings.config")}</span>
        </button>
      </DialogTrigger>
      <DialogContent
        data-testid="settings-modal"
        className="flex h-[80vh] w-[80vw] max-w-[80vw] gap-0 overflow-hidden p-0"
      >
        <DialogTitle className="sr-only">{t("settings.config")}</DialogTitle>
        {/* Left: section nav (resizable). Tablist pattern so aria-selected is
            semantically correct on the buttons. */}
        <div
          role="tablist"
          aria-orientation="vertical"
          aria-label={t("settings.sections")}
          style={{ width: navWidth }}
          className="relative flex shrink-0 flex-col gap-1 border-r bg-card p-3"
        >
          <p className="px-2 pb-1 text-xs font-semibold uppercase text-muted-foreground">
            {t("settings.title")}
          </p>
          {SECTIONS.map((s) => (
            <button
              key={s.key}
              type="button"
              role="tab"
              id={`settings-tab-${s.key}`}
              aria-controls="settings-content"
              aria-selected={active === s.key}
              onClick={() => setActive(s.key)}
              data-testid={`settings-nav-${s.key}`}
              className={cn(
                "flex items-center gap-2 rounded-md px-3 py-2 text-left text-sm transition-colors",
                active === s.key
                  ? "bg-accent font-medium text-accent-foreground"
                  : "hover:bg-accent/50",
              )}
            >
              <s.icon aria-hidden className="h-4 w-4 shrink-0" />
              <span>{t(s.label)}</span>
            </button>
          ))}
          <ResizeHandle
            onPointerDown={startResize}
            ariaLabel={t("settings.resizeNav")}
            data-testid="settings-nav-resizer"
          />
        </div>
        {/* Right: active section content */}
        <div
          role="tabpanel"
          id="settings-content"
          aria-labelledby={`settings-tab-${current.key}`}
          data-testid={`settings-section-${current.key}`}
          className="min-w-0 flex-1 overflow-y-auto p-6"
        >
          <h2 className="mb-4 text-lg font-semibold">{t(current.label)}</h2>
          {current.render()}
        </div>
      </DialogContent>
    </Dialog>
  )
}
