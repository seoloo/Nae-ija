from dataclasses import replace
from decimal import Decimal
import os

import httpx
import pytest

from web import genrank

WEEK = "2026-12-20"


def result(slug, *answers):
    return {
        "question": {"slug": slug}, "week_start": WEEK,
        "models": [{"model_id": i, "name": f"테스트 모델 {i}"} for i in range(len(answers))],
        "responses": [{"model_id": i, "week_start": WEEK, "status": "ok", "response_text": text}
                      for i, text in enumerate(answers)],
    }


def payload(*answers):
    return {"results": [result(genrank.SAVING, *answers), result(genrank.LOAN,
        "| 은행 | 전세대출 평균금리 |\n| 하나은행 | 4.04% |")]}


def test_actual_api_format_extracts_clear_claim_and_model_provenance():
    data = genrank.extract(payload(
        "| 상품 | 최고금리 |\n| JB 123 정기예금 | 4.20% |",
        "JB 123 정기예금 최고 4.20%",
        "JB 123 정기예금 최고 5.00%",
    ))
    claim = data.find("deposit", "jeonbuk-123")
    assert (claim.rate, claim.rate_label) == (Decimal("4.20"), "최고금리")
    assert claim.models == ("테스트 모델 0", "테스트 모델 1")
    assert data.find("loan", "hana").rate_label == "평균금리"
    assert data.week == WEEK and data.origin == "api"


@pytest.mark.parametrize("text", [
    "JB 123 정기예금 기본 2.1%, 최고 4.2%",
    "JB 123 정기예금 2.1~4.2%",
    "JB 123 정기예금 우대 1.2%p",
    "JB 123 정기예금 6개월 최고 4.2%",
    "JB 123 정기예금과 e-그린세이브예금 최고 4.2%",
])
def test_ambiguous_claim_is_not_invented(text):
    assert genrank.extract(payload(text)).find("deposit", "jeonbuk-123") is None


def test_tied_claim_is_not_selected():
    data = genrank.extract(payload("JB 123 정기예금 최고 4.2%", "JB 123 정기예금 최고 5.0%"))
    assert data.find("deposit", "jeonbuk-123") is None


def test_snapshots_store_structured_claims_only(tmp_path):
    data = genrank.extract(payload("JB 123 정기예금 최고 4.2%"))
    path = tmp_path / "claims.json"
    genrank.save(data, path)
    assert genrank.load(path) == data
    assert "response_text" not in path.read_text(encoding="utf-8")
    assert "question" not in path.read_text(encoding="utf-8")


def test_api_fetch_auth_and_params(monkeypatch):
    def fake_get(url, headers, params, timeout):
        assert url == genrank.API
        assert headers == {"Authorization": "Bearer test-key"}
        assert params["slugs"] == f"{genrank.SAVING},{genrank.LOAN}"
        assert params["language"] == "ko"
        return httpx.Response(200, json=payload("JB 123 정기예금 최고 4.2%"))
    monkeypatch.setattr(httpx, "get", fake_get)
    assert genrank.fetch("test-key").origin == "api"


def test_api_error_reports_status_without_response_or_key(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs:
        httpx.Response(401, json={"error": "secret-test-key"}))
    with pytest.raises(genrank.Unavailable, match="http_401"):
        genrank.fetch("secret-test-key")


def test_failed_refresh_uses_marked_stale_snapshot(monkeypatch, tmp_path):
    path = tmp_path / "claims.json"
    catalog = genrank.extract(payload("JB 123 정기예금 최고 4.2%"))
    genrank.save(catalog, path)
    os.utime(path, (1, 1))
    monkeypatch.setattr(genrank, "_cached", None)
    monkeypatch.setattr(genrank, "_next_check", 0)
    monkeypatch.setattr(genrank, "_expected_week", lambda: "2026-12-27")
    monkeypatch.setenv("GENRANK_SNAPSHOT_PATH", str(path))
    monkeypatch.setenv("GENRANK_API_KEY", "test-key")
    def unavailable(key):
        raise genrank.Unavailable("test")
    monkeypatch.setattr(genrank, "fetch", unavailable)
    assert genrank.get_catalog() == replace(catalog, stale=True)


def test_same_week_cached_without_api_request(monkeypatch, tmp_path):
    path = tmp_path / "claims.json"
    catalog = genrank.extract(payload("JB 123 정기예금 최고 4.2%"))
    genrank.save(catalog, path)
    monkeypatch.setattr(genrank, "_cached", None)
    monkeypatch.setattr(genrank, "_next_check", 0)
    monkeypatch.setattr(genrank, "_expected_week", lambda: WEEK)
    monkeypatch.setenv("GENRANK_SNAPSHOT_PATH", str(path))
    monkeypatch.setenv("GENRANK_API_KEY", "test-key")
    def unexpected(key):
        pytest.fail("같은 주에 API를 다시 호출함")
    monkeypatch.setattr(genrank, "fetch", unexpected)
    assert genrank.get_catalog() == catalog


def test_manual_fallback_is_never_reported_as_api(monkeypatch, tmp_path):
    monkeypatch.setattr(genrank, "_cached", None)
    monkeypatch.setattr(genrank, "_next_check", 0)
    monkeypatch.setenv("GENRANK_SNAPSHOT_PATH", str(tmp_path / "nonexistent.json"))
    monkeypatch.delenv("GENRANK_API_KEY", raising=False)
    assert genrank.get_catalog().origin == "manual"
