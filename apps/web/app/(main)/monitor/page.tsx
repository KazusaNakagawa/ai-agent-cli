export const dynamic = "force-dynamic"

import { getServerT } from "@/lib/i18n/server"

import { MonitorDashboard } from "@/components/screens/MonitorDashboard"

export default async function MonitorPage() {
  const t = await getServerT()
  return (
    <div className="space-y-4">
      <header>
        <h2 className="text-xl font-semibold">{t("nav.monitor")}</h2>
        <p className="text-sm text-muted-foreground">
          {t("monitor.description")}
        </p>
      </header>
      <MonitorDashboard />
    </div>
  )
}
