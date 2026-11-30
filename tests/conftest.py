import pytest


@pytest.fixture(autouse=True)
def isolated_store(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path_factory.mktemp("codemap-data")))
    monkeypatch.delenv("CODEMAP_DATA", raising=False)
