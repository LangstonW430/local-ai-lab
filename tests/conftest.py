import pytest


@pytest.fixture(autouse=True)
def isolated_lab(tmp_path, monkeypatch):
    """Every test gets its own private-data root and work folder."""
    monkeypatch.setenv("LAB_ROOT", str(tmp_path / "lab"))
    monkeypatch.setenv("LAB_WORK", str(tmp_path / "work"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    (tmp_path / "lab").mkdir()
    return tmp_path / "lab"
