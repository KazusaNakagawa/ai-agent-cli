"use client"
import { useRouter } from "next/navigation"
import { useCallback, useEffect, useState } from "react"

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
import { Input } from "@/components/ui/input"
import {
  type CredentialSource,
  credentialError,
  fetchCredentialSources,
  fetchCredentialStorage,
} from "@/lib/credentials"

type Props = { initial: Record<string, boolean> }

type Field = { name: string; label: string; secret: boolean }

// Mirrors apps/python/src/credentials.ALLOWED_KEYS so the UI lists exactly
// what the backend will accept.
const FIELDS: Field[] = [
  { name: "DISCORD_TOKEN", label: "Discord bot token", secret: true },
  { name: "CHANNEL_ID", label: "Discord channel id", secret: false },
  { name: "NOTION_API_KEY", label: "Notion integration key", secret: true },
  { name: "NOTION_DATABASE_ID", label: "Notion database id", secret: false },
  { name: "NOTION_DATABASE_ID_JOURNAL", label: "Notion journal database id", secret: false },
  { name: "ANTHROPIC_API_KEY", label: "Anthropic API key", secret: true },
]

export function CredentialsForm({ initial }: Props) {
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
      setError("Value is required")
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
          ? `Stored as plain text in ${filePath} (this machine has no OS keychain).`
          : "Stored in the OS keychain."}{" "}
        Existing values are never shown — only whether each key is set.
      </p>
      {FIELDS.map((f) => {
        const set = Boolean(status[f.name])
        return (
          <Card key={f.name}>
            <CardContent className="flex items-center justify-between gap-4 pt-6">
              <div className="space-y-1">
                <p className="font-medium">{f.label}</p>
                <p className="text-xs font-mono text-muted-foreground">
                  {f.name}
                </p>
              </div>
              <div className="flex items-center gap-3">
                {sources[f.name] === "env" && (
                  <Badge
                    variant="outline"
                    title={
                      filePath
                        ? `Stored as plain text in ${filePath}.`
                        : "Read from .env or the shell, not the OS keychain. Set it here, then remove it from .env."
                    }
                    data-testid={`source-env-${f.name}`}
                  >
                    From .env
                  </Badge>
                )}
                <Badge
                  variant={set ? "default" : "secondary"}
                  data-testid={`status-${f.name}`}
                >
                  {set ? "Set" : "Not set"}
                </Badge>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => openEdit(f)}
                  disabled={busy === f.name}
                  data-testid={`update-${f.name}`}
                >
                  {set ? "Update" : "Set"}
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
                  Delete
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
                  {status[editing.name] ? "Update" : "Set"} {editing.label}
                </DialogTitle>
                <DialogDescription>
                  {filePath
                    ? `Stored as plain text in ${filePath} (this machine has no OS keychain) as`
                    : "Stored in the OS keychain under"}
                  <code className="ml-1 font-mono">{editing.name}</code>.
                </DialogDescription>
              </DialogHeader>
              <Input
                autoFocus
                type={editing.secret ? "password" : "text"}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                placeholder={
                  editing.secret ? "••••••••••" : "Paste the value"
                }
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
                  Cancel
                </Button>
                <Button
                  onClick={() => void save()}
                  disabled={busy === editing.name}
                  data-testid="credential-save"
                >
                  Save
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
