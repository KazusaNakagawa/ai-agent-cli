import { UsageDashboard } from "@/components/screens/UsageDashboard"

export const dynamic = "force-dynamic"

import { getServerT } from "@/lib/i18n/server"

export default async function UsagePage() {
  const t = await getServerT()
  return (
    <div className="space-y-4">
      <header>
        <h2 className="text-xl font-semibold">{t("settings.usage")}</h2>
        <p className="text-sm text-muted-foreground">
          {t("usage.description")}
        </p>
      </header>
      <UsageDashboard />
    </div>
  )
}
