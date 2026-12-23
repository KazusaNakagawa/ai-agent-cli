"use client"
import { Container } from "lucide-react"
import Link from "next/link"
import { usePathname } from "next/navigation"

import { useT } from "@/components/I18nProvider"
import { SERVICES, serviceForPath } from "@/lib/services"
import { cn } from "@/lib/utils"

export function ServiceTabs({ inDocker = false }: { inDocker?: boolean }) {
  const pathname = usePathname()
  const activeId = serviceForPath(pathname).id
  const t = useT()

  return (
    <nav
      data-testid="service-tabs"
      aria-label={t("serviceTabs.label")}
      className="flex items-center gap-1 border-b px-8 py-2"
    >
      {SERVICES.map((service) => {
        const active = service.id === activeId
        return (
          <Link
            key={service.id}
            href={service.defaultHref}
            data-testid={`service-tab-${service.id}`}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex items-center rounded-md px-3 py-1.5 transition-colors",
              active
                ? "bg-accent text-accent-foreground"
                : "text-muted-foreground hover:bg-accent/50",
            )}
          >
            <service.icon aria-hidden className="h-4 w-4" />
            <span className="sr-only">{t(service.labelKey)}</span>
          </Link>
        )
      })}
      {inDocker && (
        <span
          data-testid="runtime-badge"
          data-tip={t("serviceTabs.docker")}
          className="ml-auto flex items-center px-1 text-muted-foreground"
        >
          <Container aria-hidden className="h-4 w-4" />
          <span className="sr-only">{t("serviceTabs.docker")}</span>
        </span>
      )}
    </nav>
  )
}
