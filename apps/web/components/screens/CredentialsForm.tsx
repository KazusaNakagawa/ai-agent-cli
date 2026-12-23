"use client"
import { useRouter } from "next/navigation"
import { useCallback, useEffect, useState } from "react"

import { useT } from "@/components/I18nProvider"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { SecretInput } from "@/components/ui/secret-input"
import {
  type CredentialSource,
  credentialError,
  fetchCredentialSources,
  fetchCredentialStorage,
} from "@/lib/credentials"
import type { MessageKey } from "@/lib/i18n/messages/en"
import { rich } from "@/lib/i18n/rich"

type Props = { initial: Record<string, boolean> }

type Field = { name: string; label: MessageKey }

// Mirrors apps/python/src/credentials.ALLOWED_KEYS so the UI lists exactly
// what the backend will accept.
const FIELDS: Field[] = [
  { name: "DISCORD_TOKEN", label: "cred.DISCORD_TOKEN" },
  { name: "CHANNEL_ID", label: "cred.CHANNEL_ID" },
  { name: "NOTION_API_KEY", label: "cred.NOTION_API_KEY" },
  { name: "NOTION_DATABASE_ID", label: "cred.NOTION_DATABASE_ID" },
  { name: "NOTION_DATABASE_ID_JOURNAL", label: "cred.NOTION_DATABASE_ID_JOURNAL" },
  { name: "ANTHROPIC_API_KEY", label: "cred.ANTHROPIC_API_KEY" },
]

export function CredentialsForm({ initial }: Props) {
  const t = useT()
  const router = useRouter()
  const [status, setStatus] = useState<Record<string, boolean>>(initial)
  const [editing, setEditing] = useState<Field | null>(null)
  const [draft, setDraft] = useState("")
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [sources, setSources] = useState<Record<string, CredentialSource>>({})
  // The .env path when there is no OS keychain, otherwise null.
  const [filePath, setFilePath] = useState<string | null>(null)
  useEffect(() => {
    // Advisory like the sources badge: on failure the keychain wording stays.
    fetchCredentialStorage()
      .then((s) => setFilePath(s.backend === "file" ? s.path : null))
      .catch(() => setFilePath(null))
  }, [])

  // Best effort: the source badge is advisory, so a failed fetch just hides it.
  const refreshSources = useCallback(() => {
    fetchCredentialSources()
      .then((next) => {
        setSources(next)
        // Deleting the keychain entry can leave an .env value in effect, so
        // "set" follows the resolved source rather than the last mutation.
        setStatus(
          Object.fromEntries(Object.entries(next).map(([k, v]) => [k, v !== null])),
        )
      })
      .catch(() => setSources({}))
  }, [])
  useEffect(refreshSources, [refreshSources])

  const openEdit = (f: Field) => {
    setEditing(f)
    setDraft("")
    setError(null)
  }
  const closeEdit = () => {
    setEditing(null)
    setDraft("")
  }

  const save = async () => {
    if (!editing) return
    const value = draft.trim()
    if (value === "") {
      setError(t("cred.valueRequired"))
      return
    }
    setBusy(editing.name)
    setError(null)
    const res = await fetch(
      `/api/credentials/${encodeURIComponent(editing.name)}`,
      {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ value }),
      },
    )
    setBusy(null)
    if (!res.ok) {
      setError(await credentialError(res, "PUT"))
      return
    }
    setStatus((prev) => ({ ...prev, [editing.name]: true }))
    refreshSources()
    closeEdit()
    router.refresh()
  }

  const remove = async (name: string) => {
    setBusy(name)
    setError(null)
    const res = await fetch(`/api/credentials/${encodeURIComponent(name)}`, {
      method: "DELETE",
    })
    setBusy(null)
    if (!res.ok) {
      setError(await credentialError(res, "DELETE"))
      return
    }
    setStatus((prev) => ({ ...prev, [name]: false }))
    refreshSources()
    router.refresh()
  }

  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground" data-testid="credential-storage">
        {filePath
          ? t("cred.storedFile", { path: filePath })
          : t("cred.storedKeychain")}{" "}
        {t("cred.neverShown")}
      </p>
      {FIELDS.map((f) => {
        const set = Boolean(status[f.name])
        return (
          <Card key={f.name}>
            <CardContent className="flex items-center justify-between gap-4 pt-6">
              <div className="space-y-1">
                <p className="font-medium">{t(f.label)}</p>
                <p className="text-xs font-mono text-muted-foreground">
                  {f.name}
                </p>
              </div>
              <div className="flex items-center gap-3">
                {sources[f.name] === "env" && (
                  <Badge
                    variant="outline"
                    data-tip={
                      filePath
                        ? t("cred.envFileTip", { path: filePath })
                        : t("cred.envTip")
                    }
                    data-testid={`source-env-${f.name}`}
                  >
                    {t("cred.fromEnv")}
                  </Badge>
                )}
                <Badge
                  variant={set ? "default" : "secondary"}
                  data-testid={`status-${f.name}`}
                >
                  {set ? t("cred.set") : t("cred.notSet")}
                </Badge>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => openEdit(f)}
                  disabled={busy === f.name}
                  data-testid={`update-${f.name}`}
                >
                  {set ? t("cred.update") : t("cred.setAction")}
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => void remove(f.name)}
                  // An .env value has no keychain entry to delete; without a
                  // keychain, the file itself is what gets edited.
                  disabled={!set || (!filePath && sources[f.name] === "env") || busy === f.name}
                  data-testid={`delete-${f.name}`}
                >
                  {t("common.delete")}
                </Button>
              </div>
            </CardContent>
          </Card>
        )
      })}

      <Dialog
        open={editing !== null}
        onOpenChange={(open) => {
          if (!open) closeEdit()
        }}
      >
        <DialogContent>
          {editing && (
            <>
              <DialogHeader>
                <DialogTitle>
                  {t(status[editing.name] ? "cred.dialogTitleUpdate" : "cred.dialogTitleSet", {
                    label: t(editing.label),
                  })}
                </DialogTitle>
                <DialogDescription>
                  {rich(
                    filePath
                      ? t("cred.dialogFile", { path: filePath })
                      : t("cred.dialogKeychain"),
                    { name: <code className="font-mono">{editing.name}</code> },
                  )}
                </DialogDescription>
              </DialogHeader>
              <SecretInput
                autoFocus
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                placeholder="••••••••••"
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault()
                    void save()
                  }
                }}
                data-testid="credential-draft"
              />
              {error && (
                <p
                  className="text-sm text-destructive"
                  data-testid="credential-error"
                >
                  {error}
                </p>
              )}
              <DialogFooter>
                <Button variant="ghost" onClick={closeEdit}>
                  {t("common.cancel")}
                </Button>
                <Button
                  onClick={() => void save()}
                  disabled={busy === editing.name}
                  data-testid="credential-save"
                >
                  {t("common.save")}
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>

      {error && !editing && (
        <p className="text-sm text-destructive" data-testid="generic-error">
          {error}
        </p>
      )}
    </div>
  )
}
