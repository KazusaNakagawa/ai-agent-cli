"""#639: a headless chat turn must not inherit the operator's tool permissions.

Chat reads briefings and web results, so without these flags a prompt injection
could reach whatever the local Claude settings pre-approve (shell, files,
account connectors).
"""
import pytest

from web.routers.chat import chat_tool_flags


def _value(flags: list[str], name: str) -> str:
    return flags[flags.index(name) + 1]


@pytest.mark.parametrize("dirs", [None, []])
def test_chat_only_gets_web_search(dirs):
    flags = chat_tool_flags(dirs)
    assert _value(flags, "--tools") == "WebSearch"
    assert _value(flags, "--allowedTools") == "WebSearch"
    assert "--strict-mcp-config" in flags
    assert "--disable-slash-commands" in flags
    # Overrides a `defaultMode` such as acceptEdits from the operator's settings.
    assert _value(flags, "--permission-mode") == "default"


def test_trusted_write_dirs_add_file_tools_but_never_a_shell():
    flags = chat_tool_flags(["/notes"])
    assert _value(flags, "--tools") == "WebSearch,Read,Write,Edit"
    assert _value(flags, "--allowedTools") == "WebSearch"
    assert "--strict-mcp-config" in flags
    # The trust flags from build_journal_cmd already set the mode.
    assert "--permission-mode" not in flags
