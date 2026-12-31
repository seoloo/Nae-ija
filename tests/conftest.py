"""저장소의 이번 주 목록이나 앞 테스트의 상태가 결과에 섞이지 않게 한다."""

import pytest

from web import discover, genrank, history


@pytest.fixture(autouse=True)
def isolated_catalog(monkeypatch, tmp_path):
    monkeypatch.delenv("FSS_API_KEY", raising=False)
    monkeypatch.setattr(discover, "FILE", tmp_path / "catalog.json")
    monkeypatch.setattr(history, "FILE", tmp_path / "loan_history.json")
    monkeypatch.setattr(genrank, "_cached", None)
    monkeypatch.setattr(genrank, "_next_check", 0.0)
    monkeypatch.setattr(genrank, "_job", None)
