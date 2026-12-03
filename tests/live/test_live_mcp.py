"""Live: the MCP server as a real stdio subprocess, as an MCP client launches it."""

import json
import os
import sys

import pytest

pytest.importorskip("mcp.server.mcpserver")
import anyio  # noqa: E402


def test_mcp_stdio_end_to_end(section, tmp_path):
    from mcp.client.client import Client
    from mcp.client.stdio import StdioServerParameters

    env = dict(os.environ, ONENOTE_DESKTOP_BACKUP_DIR=str(tmp_path / "backups"))
    params = StdioServerParameters(command=sys.executable,
                                   args=["-m", "onenote_desktop", "mcp"], env=env)
    sec_path = section[1]

    async def go():
        async with Client(params) as c:
            async def call(name, **args):
                r = await c.call_tool(name, args)
                assert not r.is_error, r.content[0].text
                return r.content[0].text

            made = json.loads(await call("onenote_create_page", section=sec_path,
                                         markdown="# Via MCP\n\n- [ ] first\n- [ ] second"))
            page = made["path"]
            await call("onenote_check_todo", page=page, match="second")
            await call("onenote_insert", page=page, markdown="note under list", after="second")
            md = await call("onenote_read_page", page=page)
            assert md == "# Via MCP\n\n- [ ] first\n- [x] second\n\nnote under list\n"

            replaced = json.loads(await call("onenote_replace_page", page=page, markdown="gone"))
            await call("onenote_restore", backup=replaced["backup"])
            assert "- [x] second" in await call("onenote_read_page", page=page)

            todos = json.loads(await call("onenote_todos", selector=sec_path))
            assert [t["text"] for t in todos] == ["first"]

            bad = await c.call_tool("onenote_check_todo", {"page": page, "match": "nope"})
            assert bad.is_error and "No to-do" in bad.content[0].text

    anyio.run(go)
