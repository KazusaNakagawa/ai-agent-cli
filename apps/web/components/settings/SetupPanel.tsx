"use client"
import Link from "next/link"

import { useT } from "@/components/I18nProvider"

import { Button } from "@/components/ui/button"

// Opens the wizard in re-run mode. Server state is left alone, so closing the
// tab or navigating away mid-wizard never locks the app.
export function SetupPanel() {
  const t = useT()
  return (
    <div className="space-y-3 text-sm">
      <p className="text-muted-foreground">
        {t("setup.description")}
      </p>
      <Button asChild>
        <Link href="/?rerun=1" data-testid="rerun-setup">
          {t("setup.rerun")}
        </Link>
      </Button>
    </div>
  )
}
