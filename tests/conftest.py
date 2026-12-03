import pytest

from onenote_test_data import FakeClient, PNG_BYTES


@pytest.fixture
def fake_client():
    return FakeClient()


@pytest.fixture
def png_b64():
    import base64

    return base64.b64encode(PNG_BYTES).decode()
