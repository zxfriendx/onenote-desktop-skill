import sys

from onenote_desktop.doctor import format_checks, run_checks


def test_doctor_offline_reports_basics():
    checks = run_checks(connect=False)
    names = [c.name for c in checks]
    assert names[:3] == ["onenote-desktop", "Python", "Windows"]
    assert checks[2].ok is (sys.platform == "win32")
    text = format_checks(checks)
    assert "[OK  ] Python" in text
    if sys.platform != "win32":
        assert "[FAIL] Windows" in text and "COM API" in text
