"""Fixtures for live tests against the real OneNote desktop app.

Opt-in: set ONENOTE_LIVE=1 (Windows with OneNote only). Every test session creates
a throwaway notebook in a temporary folder, so your own notebooks are never
touched; it is closed and deleted afterwards.
"""

import os
import shutil
import sys
import tempfile
import time
import uuid

import pytest

LIVE = os.environ.get("ONENOTE_LIVE") == "1" and sys.platform == "win32"


def pytest_collection_modifyitems(config, items):
    if LIVE:
        return
    skip = pytest.mark.skip(reason="live OneNote tests: set ONENOTE_LIVE=1 on Windows")
    for item in items:
        if "tests" + os.sep + "live" in str(item.fspath):
            item.add_marker(skip)


@pytest.fixture(scope="session")
def client():
    from onenote_desktop import OneNoteClient

    return OneNoteClient()


@pytest.fixture(scope="session")
def notebook(client):
    """(notebook_id, folder) of a throwaway notebook."""
    from onenote_desktop.client import CFT_NOTEBOOK

    folder = os.path.join(tempfile.mkdtemp(prefix="onenote-live-"), "LiveTestNotebook")
    nb_id = client.open_hierarchy(folder, "", CFT_NOTEBOOK)
    yield nb_id, folder
    try:
        client.close_notebook(nb_id)
    finally:
        time.sleep(1)  # let OneNote release its file handles
        shutil.rmtree(os.path.dirname(folder), ignore_errors=True)


@pytest.fixture
def section(client, notebook):
    """A fresh, empty section for each test: (section_id, section_path)."""
    from onenote_desktop.write import Writer

    name = "t-" + uuid.uuid4().hex[:8]
    sec_id = Writer(client).create_section(notebook[0], name)
    return sec_id, f"LiveTestNotebook/{name}"


@pytest.fixture
def writer(client):
    from onenote_desktop.write import Writer

    return Writer(client)


@pytest.fixture
def read_md(client):
    from onenote_desktop import convert_page

    def _read(page_id, **kw):
        return convert_page(client.page_xml(page_id), **kw).markdown

    return _read
