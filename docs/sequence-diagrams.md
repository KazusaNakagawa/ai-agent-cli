# Sequence Diagrams

主要フローの処理シーケンス（Mermaid）。コードを読む前の見取り図として使う。

- [1. 日次ブリーフィング（バッチ実行）](#1-日次ブリーフィングバッチ実行)
- [2. Web UI からのブリーフィング実行](#2-web-ui-からのブリーフィング実行)
- [3. ブリーフィング QA チャット（SSE）](#3-ブリーフィング-qa-チャットsse)
- [4. Journal ブレストチャット](#4-journal-ブレストチャット)
- [5. 認証とクレデンシャル解決](#5-認証とクレデンシャル解決)
- [6. チャット回答の Notion 追記](#6-チャット回答の-notion-追記)

---

## 1. 日次ブリーフィング（バッチ実行）

`bin/workflow.sh run daily` → `briefing` ワークフロー → `python -m src.handler` の経路。claude CLI を最大 3 本並列実行し、
メイン分析が落ちたときだけ全体を失敗させる（セクタースイープは劣化継続）。
3 本目の保有銘柄示唆は `--json-schema` で BriefScript を受け取り、検証して「自分への示唆」に描画する。
メイン分析は保有銘柄の示唆を書かず、個別ニュースも調べない（#511、二重生成の回避）。保有銘柄示唆が失敗したときは、
株価データから作った見出しに「〔未確認〕本日の示唆は生成できませんでした。」を添えて出す。
generator の戻り値は `BriefingDocument`（IR、#513）で、株価スナップショットとセクションの並びを持つ。
セクタースイープも `--json-schema` で受け取り、監視セクター名を enum で固定して検証する（#514）。
検証が 2 回とも通らなければセクター失敗として扱い、従来どおりリカバリ対象の失敗注記を残す。
quotes があるときはメイン分析も `--json-schema` で受け取り（#515）、サマリー・ストーリー・地政学・為替・参考記事を
`MainBlock` に入れる。為替の数値は fetcher のブロックをそのまま描画し、LLM はコメントだけを書く。
メイン分析の検証が 2 回とも通らなければメイン失敗として扱い、セクター動向のみの劣化版を出す。
quotes がないときのメイン分析は従来の Markdown プロンプトで、`MarkdownSection` に入る。
Discord とローカル MD はこの IR を `render_document_markdown` で Markdown にしてから送る。
Notion は `render_document_notion` で IR から直接ブロックを作り（#516）、確信度を色付きラベル、
［n］を出典へのリンク、地政学をテーブル、サマリーをコールアウトにする。`MarkdownSection` だけは
従来の `markdown_to_notion_blocks` で変換する。

エントリポイント: `apps/python/src/handler.py:29` (`lambda_handler`)

```mermaid
sequenceDiagram
    autonumber
    actor Op as Operator
    participant Sh as bin/workflow.sh
    participant H as src.handler
    participant YF as fetcher.stocks
    participant G as generator.briefing
    participant CLI as claude CLI
    participant MD as notifier.local_md
    participant DC as notifier.discord
    participant NT as notifier.notion

    Op->>Sh: ./bin/workflow.sh run daily
    Note over Sh: caffeinate で再 exec
    Sh->>H: workflow: briefing
    Note over H: _preflight（未設定は WARN）

    alt 当日 MD が既にある
        H-->>Sh: skipped
    else 実行する
        H->>YF: fetch_stock_snapshot
        YF-->>H: 前日比テキスト + quotes
        H->>G: generate_briefing(stocks, quotes)

        par メイン分析
            G->>CLI: run_claude(main, json_schema)（quotes がないときは Markdown）
            CLI-->>G: BriefScript JSON + usage
        and セクタースイープ
            G->>CLI: run_claude(sectors, json_schema)
            CLI-->>G: BriefScript JSON + usage
        and 保有銘柄示唆（quotes があるとき）
            G->>CLI: run_claude(holdings, json_schema)
            CLI-->>G: BriefScript JSON + usage
            Note over G: Pydantic 検証（失敗時は 1 回だけ再生成）→ quotes で見出しを描画
        end

        alt 保有銘柄示唆が成功
            Note over G: MainBlock の中に HoldingsBlock を置く（為替と参考記事の間）
        else 保有銘柄示唆が失敗
            Note over G: content なしの HoldingsBlock（描画時に quotes だけの見出し + 〔未確認〕注記）
        end

        alt メインとセクターが両方失敗
            G-->>H: RuntimeError
        else メインのみ失敗
            G-->>H: BriefingDocument（失敗注記 + セクター動向）
        else セクターのみ失敗
            G-->>H: BriefingDocument（本文 + 失敗注記）
        else 両方成功
            G-->>H: BriefingDocument（本文 + セクター動向）
        end

        Note over H: looks_like_briefing_document（MainBlock があれば検証済み、なければ looks_like_briefing）
        H->>MD: save_briefing_document（briefing_<date>.json）
        H->>MD: save_briefing_md
        Note over H: index_briefings は best-effort

        opt Discord 設定済み
            H->>DC: send_to_discord
        end
        opt Notion 設定済み
            Note over H: render_document_notion で IR から直接ブロックを作る（#516）
            H->>NT: send_to_notion(blocks) + metrics
            NT-->>H: page_url
        end
        H-->>Sh: 200 Briefing sent
    end

    opt 金曜のみ
        Sh->>H: python -m src.weekly_handler
    end
```

---

## 2. Web UI からのブリーフィング実行

POST は 202 を即返し、実処理は FastAPI の `BackgroundTasks` に載る。
フロントは `GET /api/run/{job_id}` を終端ステータスまでポーリングする。

エントリポイント: `apps/python/web/routers/run.py:55`

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant W as Next.js /run
    participant PX as Next.js proxy
    participant API as FastAPI
    participant JS as src.job_store
    participant BG as BackgroundTasks
    participant H as lambda_handler

    U->>W: 実行ボタン
    W->>PX: POST /api/run
    PX->>API: 転送（Bearer 付与 / no-store）
    Note over API: require_bearer で検証
    API->>JS: create_job
    JS-->>API: status=queued
    API->>BG: add_task
    API-->>W: 202 job_id

    BG->>JS: mark_running
    BG->>H: lambda_handler（図 1）

    loop 終端まで polling
        W->>PX: GET /api/run/{job_id}
        PX->>API: 転送
        API->>JS: get_job
        JS-->>API: status
        API-->>W: queued / running / done / failed
    end

    alt 正常終了
        H-->>BG: 200
        BG->>JS: mark_done
    else 例外
        H-->>BG: Exception
        BG->>JS: mark_failed
    end
    W-->>U: 完了 / エラー表示
```

---

## 3. ブリーフィング QA チャット（SSE）

POST でジョブを作って 202 を返し、別コネクションの SSE で本文を流す 2 段構え。
SSE はバッファ全量を replay してから tail するので、途中で再アタッチしても取りこぼさない。

エントリポイント: `apps/python/web/routers/chat.py:345`（POST）/ `:485`（stream）/ `:499`（cancel）

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant W as chatStore / bridge
    participant API as FastAPI chat
    participant RAG as local_llm 検索
    participant CJS as chat_job_store
    participant BG as _run_chat_job
    participant CLI as claude CLI

    U->>W: 質問（date / search_history）
    W->>API: POST /api/chat
    Note over API: 当日 briefing MD が無ければ 404

    opt search_history=true
        API->>RAG: 過去ブリーフィング検索
        alt Ollama 未起動など
            RAG-->>API: OllamaUnavailable
            API-->>W: 503
        else 取得成功
            RAG-->>API: chunk
        end
    end
    opt Obsidian 設定済み
        API->>RAG: vault 検索
        Note over API: 失敗しても WARN のみで継続
    end

    API->>CJS: create_job
    API-->>W: 202 job_id
    W->>API: GET /api/chat/{job_id}/stream
    API-->>W: text/event-stream 開始

    BG->>CJS: mark_running
    BG->>CLI: Popen（stderr は別スレッドで drain）

    loop stdout 1 行ごと
        CLI-->>BG: stream-json
        BG->>CJS: append_event
        CJS-->>API: snapshot_events_since
        API-->>W: SSE data
        W-->>U: 逐次描画
    end

    opt 中断
        U->>W: キャンセル
        W->>API: DELETE /api/chat/{job_id}
        API->>CLI: terminate（冪等 / 常に 204）
    end

    alt returncode 0
        BG->>CJS: mark_done
    else resume 先が消えている
        Note over BG: session ファイルを削除
        BG->>CJS: stale_session → mark_done
    else その他の異常終了
        BG->>CJS: error → mark_failed
    end
    Note over BG,CJS: usage をログし猶予後に GC
```

---

## 4. Journal ブレストチャット

図 3 のジョブ / SSE 機構をそのまま再利用し、入力コンテキストの作り方だけが異なる。
直近 N 日分の journal エントリを untrusted input として system prompt に載せる。

エントリポイント: `apps/python/web/routers/chat.py:452`

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant W as journalChatStore
    participant API as FastAPI chat
    participant JST as journal_store
    participant CFG as src.config
    participant CJS as chat_job_store
    participant CLI as claude CLI

    U->>W: ブレスト質問（days=7）
    W->>API: POST /api/journal/chat
    API->>JST: list_files（新しい順）

    loop 最新 days 日分
        API->>JST: read_entry
        JST-->>API: 本文
    end
    Note over API: 40k 文字で打ち切り

    alt エントリなし
        API-->>W: 404
    else あり
        API->>CFG: trusted_write_dirs
        CFG-->>API: 事前承認する書き込み先
        API->>CJS: create_job
        API-->>W: 202 job_id
        W->>API: GET /api/chat/{job_id}/stream
        API->>CLI: Popen（build_journal_cmd）
        Note over API,CLI: 以降は図 3 と同一
    end
```

---

## 5. 認証とクレデンシャル解決

API 側の Bearer と、claude サブプロセスに渡す env（`auth_mode` 依存）は別物。
`ANTHROPIC_API_KEY` を触るのは `build_env()` だけ、という不変条件を図示する。

エントリポイント: `apps/python/web/auth.py:35` / `apps/python/src/claude_runner.py:119`

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant API as FastAPI
    participant TK as session-token
    participant ST as src.state
    participant CR as build_env
    participant KC as credentials
    participant CLI as claude CLI

    C->>API: Bearer トークン付きリクエスト
    API->>TK: _ensure_token（無ければ生成 / 0600）
    TK-->>API: expected token

    alt ヘッダ無し
        API-->>C: 401 Missing Bearer token
    else 不一致
        API-->>C: 401 Invalid Bearer token
    else 一致
        API->>ST: read_state().auth_mode
        ST-->>API: cli または api
        API->>CR: build_env(auth_mode)
        alt cli モード（既定）
            Note over CR: ANTHROPIC_API_KEY を env から除去
        else api モード
            CR->>KC: get_credential
            KC-->>CR: Keychain → .env の順で解決
            Note over CR: env に注入
        end
        CR-->>API: env
        API->>CLI: subprocess 起動
    end
```

---

## 6. チャット回答の Notion 追記

Notion への追記ロジックは API 側ではなくローカルの `/notion-import` スキルが持つ。
エンドポイントは **ローカル md への追記**・claude CLI サブプロセスの起動・ステータス変換を担当する。

ローカル md（`output/briefing/briefing_<date>.md`）への追記は Notion 認証チェックより**先**に実行される。
Notion 側が落ちても Q&A がローカルに残るようにするためで、結果は `local_path` / `local_saved` /
`local_error` としてレスポンスに載る。チャット画面は保存を明示クリックではなく、
Notion 認証情報が揃っていれば回答確定ごとに**自動発火**する。

`local_saved: true` が返ると、Q&A 画面（分割ビュー）は開いている md だけを 1 回だけ再取得して
右ペインを更新する（ポーリングではなくイベント駆動 / Issue #436）。

エントリポイント: `apps/python/web/routers/chat.py` の `post_chat_notion_import` / `_append_to_local_briefing`

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant W as チャット画面
    participant API as FastAPI chat
    participant MD as output/briefing/*.md
    participant KC as credentials
    participant CLI as claude CLI
    participant MCP as Notion MCP
    participant N as Notion

    Note over W: 回答確定時に自動発火（Notion 認証が揃っている場合）
    W->>API: POST /api/chat/notion-import
    API->>MD: 当日 briefing md に `## 追記:` を追記
    Note over API: 認証チェックより先。Notion が落ちても<br/>ローカルには残す
    MD-->>API: local_path / local_error
    API->>KC: NOTION_API_KEY / DATABASE_ID
    KC-->>API: 値または未設定

    alt 未設定
        API-->>W: 400（不足キー名 + ローカル保存の結果を併記）
    else claude CLI が無い
        API-->>W: 502 claude CLI not found（同上）
    else 実行
        API->>CLI: subprocess.run（SKILL.md を渡す・設定は読まない・使い捨ての作業ディレクトリ）
        CLI->>MCP: 当日ブリーフィングページを検索
        MCP->>N: query / append blocks
        N-->>MCP: page URL
        MCP-->>CLI: 結果
        alt 対象ページ無し
            CLI-->>API: 該当なし
            API-->>W: 404
        else 異常終了 / タイムアウト
            CLI-->>API: エラー
            API-->>W: 502
        else 成功（ページ更新ツールが成功した場合のみ）
            CLI-->>API: page URL
            API-->>W: 200 url + local_path / local_saved / local_error
        end
    end
    W-->>U: 保存結果を表示

    opt local_saved かつ 開いている md と一致
        W->>API: GET /api/briefing/{name}（1 回だけ）
        API-->>W: 追記後の本文
        Note over W: 右ペインをその場で差し替え<br/>スクロール位置は維持
    end
```

---

## 補足

- ジョブストア（`src.job_store` / `src.chat_job_store`）はいずれもプロセス内メモリ。uvicorn を再起動すると実行中ジョブは消える。
- フロント側は画面遷移をまたいで生存させるため store + jobStore + 常駐 bridge の構成を取る（`lib/chatStore.tsx`, `lib/chatJobStore.tsx`, `lib/journalChatJobStore.tsx`）。
- claude CLI 呼び出しは必ず `src/claude_runner.py` 経由か、chat router の `build_env()` 経由。直接 `subprocess.run(["claude", ...])` を書かない（CLAUDE.md の規約）。
