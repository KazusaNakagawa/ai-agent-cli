import { RunForm } from "@/components/screens/RunForm"
import { getServerT } from "@/lib/i18n/server"

export default async function RunPage() {
  const t = await getServerT()
  return (
    <div className="space-y-4">
      <header>
        <h2 className="text-xl font-semibold">{t("nav.run")}</h2>
        <p className="text-sm text-muted-foreground">
          {t("run.description")}
        </p>
      </header>
      <RunForm />
    </div>
  )
}
