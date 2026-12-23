"use client"
import { useT } from "@/components/I18nProvider"
import { Card, CardContent } from "@/components/ui/card"
import { rich } from "@/lib/i18n/rich"

export function SessionExpiredCard() {
  const t = useT()
  return (
    <Card>
      <CardContent
        className="space-y-2 pt-6 text-sm"
        data-testid="session-expired"
      >
        <p className="font-medium text-destructive">{t("session.expired")}</p>
        <p className="text-muted-foreground">
          {rich(t("session.detail"), {
            webToken: <code className="font-mono">apps/web/.token</code>,
            agentToken: <code className="font-mono">~/.ai-agent/session-token</code>,
            serve: <code className="font-mono">bin/serve.sh</code>,
          })}
        </p>
      </CardContent>
    </Card>
  )
}
