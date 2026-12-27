export const dynamic = "force-dynamic"

import { getServerT } from "@/lib/i18n/server"

import { FileFinder } from "@/components/workspace/FileFinder"
import { WorkspaceScreen } from "@/components/screens/WorkspaceScreen"

export default async function WorkspacePage() {
  const t = await getServerT()
  return (
    <div className="space-y-4">
      <header className="flex items-start justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold">{t("nav.workspace")}</h2>
          <p className="text-sm text-muted-foreground">
          {t("workspace.description")}
          </p>
        </div>
        <FileFinder />
      </header>
      <WorkspaceScreen />
    </div>
  )
}
