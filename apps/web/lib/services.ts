import type { MessageKey } from "@/lib/i18n/messages/en"
import {
  Activity,
  BookOpen,
  ChartPie,
  FolderTree,
  Globe,
  Map,
  MessageSquare,
  NotebookPen,
  Play,
  type LucideIcon,
} from "lucide-react"

export type ServiceId = "briefing" | "journal" | "monitor" | "workspace"

// `label` is the English name (tests, fallbacks); screens render `labelKey`
// through useT() so the name follows the chosen language.
export type NavItem = {
  href: string
  label: string
  labelKey: MessageKey
  icon: LucideIcon
}

export type Service = {
  id: ServiceId
  label: string
  labelKey: MessageKey
  icon: LucideIcon
  defaultHref: string
  items: NavItem[]
}

// Single source of truth for the service model. Order matters: the first entry
// is the fallback when a route belongs to no service (Config / auth are global).
export const SERVICES: Service[] = [
  {
    id: "briefing",
    label: "Briefing",
    labelKey: "service.briefing",
    icon: BookOpen,
    defaultHref: "/portfolio",
    items: [
      { href: "/portfolio", label: "Portfolio", labelKey: "nav.portfolio", icon: ChartPie },
      { href: "/watch-sectors", label: "Watch Sectors", labelKey: "nav.watchSectors", icon: Globe },
      { href: "/geopolitical", label: "Geopolitical Risks", labelKey: "nav.geopolitical", icon: Map },
      { href: "/run", label: "Run", labelKey: "nav.run", icon: Play },
      { href: "/chat", label: "Q&A Chat", labelKey: "nav.chat", icon: MessageSquare },
      { href: "/briefing", label: "Briefing", labelKey: "nav.briefing", icon: BookOpen },
    ],
  },
  {
    id: "journal",
    label: "Journal",
    labelKey: "service.journal",
    icon: NotebookPen,
    defaultHref: "/journal",
    items: [{ href: "/journal", label: "Journal", labelKey: "nav.journal", icon: NotebookPen }],
  },
  {
    id: "monitor",
    label: "Monitor",
    labelKey: "service.monitor",
    icon: Activity,
    defaultHref: "/monitor",
    items: [{ href: "/monitor", label: "Monitor", labelKey: "nav.monitor", icon: Activity }],
  },
  {
    id: "workspace",
    label: "Workspace",
    labelKey: "service.workspace",
    icon: FolderTree,
    defaultHref: "/workspace",
    items: [{ href: "/workspace", label: "Workspace", labelKey: "nav.workspace", icon: FolderTree }],
  },
]

// Derive the active service from the current route. A service owns the path if
// any of its item hrefs matches exactly or is a path-segment prefix. First
// match wins; unmatched routes fall back to the first service (briefing).
export function serviceForPath(pathname: string): Service {
  for (const service of SERVICES) {
    for (const item of service.items) {
      if (pathname === item.href || pathname.startsWith(item.href + "/")) {
        return service
      }
    }
  }
  return SERVICES[0]
}
