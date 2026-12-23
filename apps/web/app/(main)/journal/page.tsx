export const dynamic = "force-dynamic"

import { JournalScreen } from "@/components/screens/JournalScreen"
import { getServerT } from "@/lib/i18n/server"

export default async function JournalPage() {
  const t = await getServerT()
  return (
    <div className="flex h-full flex-col gap-4">
      <header>
        <h2 className="text-xl font-semibold">{t("nav.journal")}</h2>
        <p className="text-sm text-muted-foreground">
          {t("journal.description")}
        </p>
      </header>
      <div className="min-h-0 flex-1 overflow-hidden">
        <JournalScreen />
      </div>
    </div>
  )
}
