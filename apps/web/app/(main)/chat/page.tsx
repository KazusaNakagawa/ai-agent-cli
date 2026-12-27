import { ChatSplitView } from "@/components/screens/ChatSplitView"
import { getServerT } from "@/lib/i18n/server"

export default async function ChatPage() {
  const t = await getServerT()
  // `h-full` resolves against the layout's scroll container, which already has a
  // definite height — that is what lets each pane own its own scrollbar.
  return (
    <div className="flex h-full min-h-0 flex-col gap-4">
      <header>
        <h2 className="text-xl font-semibold">{t("nav.chat")}</h2>
        <p className="text-sm text-muted-foreground">
          {t("chat.description")}
        </p>
      </header>
      <div className="min-h-0 flex-1">
        <ChatSplitView />
      </div>
    </div>
  )
}
