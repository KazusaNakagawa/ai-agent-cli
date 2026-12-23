// English UI strings: the source of truth for every key. Add a key here
// first, then its translation in ja.ts. Keys are grouped by screen with a
// dotted prefix.
export const en = {
  // Global chrome
  "sidebar.expand": "Expand sidebar",
  "sidebar.collapse": "Collapse sidebar",
  "sidebar.resize": "Resize sidebar",
  "sidebar.runInProgress": "Background job in progress",
  "serviceTabs.label": "Services",
  "serviceTabs.docker": "Running in Docker",

  // Services and navigation
  "service.briefing": "Briefing",
  "service.journal": "Journal",
  "service.monitor": "Monitor",
  "service.workspace": "Workspace",
  "nav.portfolio": "Portfolio",
  "nav.watchSectors": "Watch Sectors",
  "nav.geopolitical": "Geopolitical Risks",
  "nav.run": "Run",
  "nav.chat": "Q&A Chat",
  "nav.briefing": "Briefing",
  "nav.journal": "Journal",
  "nav.monitor": "Monitor",
  "nav.workspace": "Workspace",

  // Settings modal
  "settings.config": "Config",
  "settings.title": "Settings",
  "settings.sections": "Settings sections",
  "settings.resizeNav": "Resize settings navigation",
  "settings.usage": "Usage",
  "settings.appearance": "Appearance",
  "settings.region": "Region",
  "settings.configFile": "Config file",
  "settings.export": "Export data",
  "settings.credentials": "Credentials",
  "settings.auth": "Auth",
  "settings.setup": "Setup",

  // Appearance panel
  "appearance.theme": "Theme",
  "appearance.background": "Background",
  "appearance.language": "Language",
  "appearance.theme.light": "Light",
  "appearance.theme.dark": "Dark",
  "appearance.bg.default": "Default",
  "appearance.bg.soft": "Soft",
} as const

export type MessageKey = keyof typeof en
