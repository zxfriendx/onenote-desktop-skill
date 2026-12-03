"""The MCP server, exercised through a real in-process MCP client (fake OneNote)."""

import json

import pytest

pytest.importorskip("mcp.server.mcpserver", reason="needs the MCP SDK 2.x ([mcp] extra)")
anyio = pytest.importorskip("anyio")

from onenote_test_data import FakeClient  # noqa: E402

from onenote_desktop.mcp_server import _ComWorker, build_server  # noqa: E402


class FakeWorker(_ComWorker):
    def __init__(self):
        self.client = FakeClient()

    async def run(self, fn):
        from onenote_desktop.mcp_server import _expected_errors

        return _expected_errors(fn, self.client)


def call(tool, **args):
    from mcp.client.client import Client

    async def go():
        async with Client(build_server(FakeWorker())) as client:
            if tool is None:
                return await client.list_tools()
            return await client.call_tool(tool, args)

    return anyio.run(go)


def text(result):
    assert not result.is_error, result
    return result.content[0].text


def test_tools_are_listed_with_safety_hints():
    tools = {t.name: t for t in call(None).tools}
    assert {"onenote_search", "onenote_read_page", "onenote_todos", "onenote_append",
            "onenote_replace_page", "onenote_restore"} <= set(tools)
    assert tools["onenote_read_page"].annotations.read_only_hint is True
    assert tools["onenote_replace_page"].annotations.destructive_hint is True
    assert tools["onenote_append"].annotations.destructive_hint is False


def test_list_read_and_todos():
    tree = json.loads(text(call("onenote_list", selector="Demo/Projects", include_pages=True)))
    assert tree[0]["notebook"] == "Demo"
    assert tree[0]["children"][0]["group"] == "Projects"
    md = text(call("onenote_read_page", page="Demo/Projects/Alpha/Plan: v1?"))
    assert md.startswith("# Plan: v1?")
    todos = json.loads(text(call("onenote_todos")))
    assert [t["text"] for t in todos] == ["Open task"]


def test_errors_come_back_as_tool_errors():
    result = call("onenote_read_page", page="Nope/Nothing")
    assert result.is_error and "No page" in result.content[0].text


def test_readme_tool_count_matches():
    import pathlib
    import re

    readme = (pathlib.Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    claimed = int(re.search(r"The server exposes (\d+) tools", readme).group(1))
    assert claimed == len(call(None).tools)
