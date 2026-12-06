import { redirect } from "next/navigation"

import { apiFetch } from "@/lib/api"
import { Sidebar } from "@/components/Sidebar"
import { ServiceTabs } from "@/components/ServiceTabs"
import { TimezoneSync } from "@/components/TimezoneSync"
import { JournalChatBridge } from "@/components/journal/JournalChatBridge"
import { ChatJobStateProvider } from "@/lib/chatJobStore"
import { ChatStateProvider } from "@/lib/chatStore"
import { JobStateProvider } from "@/lib/jobStore"
import { JournalChatJobStateProvider } from "@/lib/journalChatJobStore"
import { JournalChatStateProvider } from "@/lib/journalChatStore"
import { JournalNavProvider } from "@/lib/journalNavStore"
import { isDockerRuntime } from "@/lib/runtime"
import { WorkspaceStateProvider } from "@/lib/workspaceStore"

async function isOnboarded(): Promise<boolean> {
  try {
    const res = await apiFetch("/api/state")
    if (!res.ok) return false
    const data = (await res.json()) as { onboarded?: boolean }
    return Boolean(data.onboarded)
  } catch {
    return false
  }
}

export const dynamic = "force-dynamic"

export default async function MainLayout({
  children,
}: {
  children: React.ReactNode
}) {
  // Guard: kick anyone not onboarded back to / for the wizard.
  if (!(await isOnboarded())) redirect("/")
  return (
    <JobStateProvider>
      <ChatStateProvider>
        <ChatJobStateProvider>
          <JournalChatStateProvider>
            <JournalChatJobStateProvider>
              <JournalNavProvider>
                <WorkspaceStateProvider>
                  <JournalChatBridge />
                  <TimezoneSync />
                  <div className="flex h-dvh overflow-hidden">
                    <Sidebar />
                    <main className="flex flex-1 flex-col overflow-hidden">
                      <ServiceTabs inDocker={isDockerRuntime(process.env)} />
                      <div className="flex-1 overflow-y-auto p-8">{children}</div>
                    </main>
                  </div>
                </WorkspaceStateProvider>
              </JournalNavProvider>
            </JournalChatJobStateProvider>
          </JournalChatStateProvider>
        </ChatJobStateProvider>
      </ChatStateProvider>
    </JobStateProvider>
  )
}
