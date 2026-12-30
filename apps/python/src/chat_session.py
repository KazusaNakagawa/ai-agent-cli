"""Reusable chat-session command builder for daily briefing Q&A.

Used by both ``bin/chat.py`` (interactive CLI launcher) and
``web/routers/chat.py`` (SSE endpoint). The function is intentionally
silent — print/log output stays in the callers so SSE consumers don't
receive informational text in the response stream.
"""
import uuid
from pathlib import Path

from src.prompt_safety import wrap_untrusted


def session_name_for(target_date: str) -> str:
    return f"briefing-chat-{target_date}"


def journal_session_name_for(target_date: str) -> str:
    return f"journal-chat-{target_date}"


def _trusted_write_flags(trusted_write_dirs: list[str] | None) -> list[str]:
    """Return ``--add-dir``/``--permission-mode`` flags for pre-trusted dirs.

    The claude CLI denies writes outside its default scope outright in
    headless ``-p`` mode (no prompt to approve later — see #414), so the only
    way to let Journal chat write to a known directory (e.g. a personal notes
    repo) is to grant it up front. Omitted entirely when no dirs are
    configured, so existing behavior (default-deny) is unchanged.
    """
    if not trusted_write_dirs:
        return []
    flags = ["--permission-mode", "acceptEdits"]
    for d in trusted_write_dirs:
        flags += ["--add-dir", d]
    return flags


def build_journal_cmd(
    target_date: str,
    journal_context: str,
    session_file: Path,
    trusted_write_dirs: list[str] | None = None,
    turn_hint: str | None = None,
) -> list[str]:
    """Return claude CLI args for a journaling brainstorm session.

    Mirrors ``build_cmd`` but seeds the system prompt with the user's recent
    journal entries instead of a market briefing, so the assistant can help
    brainstorm and reflect over accumulated daily notes.

    - Resume: ``claude --resume <uuid> --name <name>``
    - New:    ``claude --session-id <uuid> --name <name> --append-system-prompt <context>``

    ``trusted_write_dirs`` (#414) pre-approves directories for writes via
    ``--add-dir`` + ``--permission-mode acceptEdits`` so Journal chat can
    actually save output there instead of being silently denied. Applied on
    both resume and new sessions since the permission grant is a per-process
    CLI flag, not part of the persisted session.

    ``turn_hint`` (#719, the conversation-mode hint) is sent on resume too, as
    the only ``--append-system-prompt``; on a new session it is folded into the
    journal context, since the CLI keeps only the last one.
    """
    name = journal_session_name_for(target_date)
    trust_flags = _trusted_write_flags(trusted_write_dirs)

    if session_file.exists():
        session_id = session_file.read_text().strip()
        cmd = ["claude", "--resume", session_id, "--name", name, *trust_flags]
        if turn_hint:
            cmd += ["--append-system-prompt", turn_hint]
        return cmd

    session_id = str(uuid.uuid4())
    session_file.parent.mkdir(parents=True, exist_ok=True)
    session_file.write_text(session_id)

    context = (
        "以下はユーザーの直近の日記（ジャーナル）です。"
        "これをコンテキストとして、アイディア出し・思考の整理・次の一手の検討など、"
        "ユーザーのブレインストーミングを日本語でサポートしてください。\n\n"
        f"=== ジャーナル ===\n"
        f"{wrap_untrusted(journal_context, label='journal_entries')}\n"
        "=== END ==="
    )
    if trusted_write_dirs:
        # The working directory is read-only (#639): a bare file name would fail.
        context += (
            "\n\nファイルを保存できる場所は次のディレクトリの中だけです。"
            "保存するときは、この中の絶対パスを指定してください:\n"
            + "\n".join(f"- {d}" for d in trusted_write_dirs)
        )
    if turn_hint:
        context += f"\n\n{turn_hint}"
    return [
        "claude",
        "--session-id", session_id,
        "--name", name,
        "--append-system-prompt", context,
        *trust_flags,
    ]


def build_cmd(
    target_date: str,
    briefing_file: Path,
    session_file: Path,
    history_context: str | None = None,
    vault_context: str | None = None,
    history_search_hint: str | None = None,
) -> list[str]:
    """Return claude CLI args, resuming if a saved session exists, else creating
    a new one and persisting the UUID to ``session_file``.

    - Resume: ``claude --resume <uuid> --name <name>``
    - New:    ``claude --session-id <uuid> --name <name> --append-system-prompt <briefing>``

    ``history_context`` (#395) is retrieved cross-date excerpts from past
    briefings, injected alongside today's briefing only when a new session is
    created — a resumed session already has its context baked in, so it is
    ignored on resume.

    ``vault_context`` is retrieved excerpts from the user's Obsidian vault
    notes, injected the same way as ``history_context`` (new sessions only).

    ``history_search_hint`` (#679) tells the model to search past briefings
    itself when the retrieval index is unavailable. Unlike the excerpts it is
    sent on resume too, because the file tools are granted per turn. The CLI
    keeps only the last ``--append-system-prompt``, so it is folded into the
    one system prompt rather than passed as a second flag. The conversation-mode
    hint (#717) is joined into the same string by the caller.
    """
    name = session_name_for(target_date)

    if session_file.exists():
        session_id = session_file.read_text().strip()
        cmd = ["claude", "--resume", session_id, "--name", name]
        if history_search_hint:
            cmd += ["--append-system-prompt", history_search_hint]
        return cmd

    session_id = str(uuid.uuid4())
    session_file.parent.mkdir(parents=True, exist_ok=True)
    session_file.write_text(session_id)

    briefing_content = briefing_file.read_text()
    context = (
        f"以下は {target_date} のマーケットブリーフィングです。"
        "このブリーフィングをコンテキストとして、ユーザーの質問に日本語で回答してください。\n\n"
        f"=== マーケットブリーフィング ({target_date}) ===\n"
        f"{wrap_untrusted(briefing_content, label='previous_briefing')}\n"
        "=== END ==="
    )
    if history_context:
        context += (
            "\n\n以下は過去ブリーフィングから検索された関連抜粋です。"
            "質問が過去の日付に関する場合の参考にしてください。"
            "各抜粋は冒頭に `[ファイル名:行範囲]` の形式で出典を示しています。"
            "回答内でこれらの抜粋の内容に触れる際は、"
            "対応するファイル名（例: briefing_2026-05-01.md）を括弧書きで明記し、"
            "どの日付の情報かを読み手が追跡できるようにしてください。\n\n"
            "=== 過去ブリーフィングの関連抜粋 ===\n"
            f"{wrap_untrusted(history_context, label='historical_briefing_excerpts')}\n"
            "=== END ==="
        )
    if vault_context:
        context += (
            "\n\n以下はユーザーの Obsidian ノートから検索された関連抜粋です。"
            "各抜粋は冒頭に `[ファイル名:行範囲]` の形式で出典を示しています。"
            "回答内でこれらの抜粋の内容に触れる際は、"
            "対応するファイル名を括弧書きで明記してください。\n\n"
            "=== Obsidian ノートの関連抜粋 ===\n"
            f"{wrap_untrusted(vault_context, label='obsidian_note_excerpts')}\n"
            "=== END ==="
        )
    if history_search_hint:
        context += f"\n\n{history_search_hint}"
    return [
        "claude",
        "--session-id", session_id,
        "--name", name,
        "--append-system-prompt", context,
    ]
