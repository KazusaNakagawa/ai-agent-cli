export const dynamic = "force-dynamic"

import { BriefingDashboard } from "@/components/screens/BriefingDashboard"
import { getServerT } from "@/lib/i18n/server"

export default async function BriefingPage() {
  const t = await getServerT()
  return (
    <div className="flex h-full flex-col gap-4">
      <h1 className="text-lg font-semibold">{t("nav.briefing")}</h1>
      <div className="min-h-0 flex-1 overflow-hidden">
        <BriefingDashboard />
      </div>
    </div>
  )
}
