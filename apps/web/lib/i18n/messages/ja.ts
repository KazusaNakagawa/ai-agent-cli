import type { MessageKey } from "./en"

// Japanese UI strings. A key left out here falls back to English, so a
// screen can be translated piece by piece.
export const ja: Partial<Record<MessageKey, string>> = {
  "sidebar.expand": "サイドバーを開く",
  "sidebar.collapse": "サイドバーを閉じる",
  "sidebar.resize": "サイドバーの幅を変更",
  "sidebar.runInProgress": "バックグラウンドで実行中",
  "serviceTabs.label": "サービス",
  "serviceTabs.docker": "Docker で実行中",

  "service.briefing": "ブリーフィング",
  "service.journal": "ジャーナル",
  "service.monitor": "モニター",
  "service.workspace": "ワークスペース",
  "nav.portfolio": "ポートフォリオ",
  "nav.watchSectors": "注目セクター",
  "nav.geopolitical": "地政学リスク",
  "nav.run": "実行",
  "nav.chat": "Q&A チャット",
  "nav.briefing": "ブリーフィング",
  "nav.journal": "ジャーナル",
  "nav.monitor": "モニター",
  "nav.workspace": "ワークスペース",

  "settings.config": "設定",
  "settings.title": "設定",
  "settings.sections": "設定の項目",
  "settings.resizeNav": "設定メニューの幅を変更",
  "settings.usage": "使用量",
  "settings.appearance": "外観",
  "settings.region": "地域",
  "settings.configFile": "設定ファイル",
  "settings.export": "データのエクスポート",
  "settings.credentials": "認証情報",
  "settings.auth": "認証方式",
  "settings.setup": "セットアップ",

  "appearance.theme": "テーマ",
  "appearance.background": "背景",
  "appearance.language": "言語",
  "appearance.theme.light": "ライト",
  "appearance.theme.dark": "ダーク",
  "appearance.bg.default": "標準",
  "appearance.bg.soft": "ソフト",
}
