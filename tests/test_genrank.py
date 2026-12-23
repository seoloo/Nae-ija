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


def confirmed(data, kind, slug):
    """이번 주 API 응답에서 확인한 주장만 돌려준다."""
    claim = data.find(kind, slug)
    return claim if claim.origin == "api" else None


def got(*answers, kind="deposit", slug="jeonbuk-123"):
    claim = confirmed(genrank.extract(payload(*answers)), kind, slug)
    return claim and (str(claim.rate), claim.rate_label)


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
    "JB 123 정기예금 연 4%대",
    "JB 123 정기예금 연 **4%**대",
    "JB 123 정기예금 3~4%",
    "JB 123 정기예금 3%에서 4%",
    "JB 123 정기예금 2년 만기 최고 4.2%",
    "JB 123 정기예금 평균 4.2%",
    "JB 123 정기예금 2.1~4.2%",
    "JB 123 정기예금 우대 1.2%p",
    "JB 123 정기예금 6개월 최고 4.2%",
    "JB 123 정기예금과 e-그린세이브예금 최고 4.2%",
])
def test_ambiguous_claim_is_not_invented(text):
    assert got(text) is None


def test_tie_takes_higher_deposit_and_lower_loan_rate():
    assert got("JB 123 정기예금 최고 4.2%", "JB 123 정기예금 최고 5.0%") == ("5.0", "최고금리")
    data = genrank.extract({"results": [
        result(genrank.SAVING, "JB 123 정기예금 최고 4.2%"),
        result(genrank.LOAN, "전세대출 평균금리 하나은행 4.31%", "전세대출 평균금리 하나은행 4.04%"),
    ]})
    assert data.find("loan", "hana").rate == Decimal("4.04")


def test_two_products_on_one_line_keep_their_own_rates():
    text = ("전북은행 JB 123 정기예금은 기본 연 4.05%, 최고 연 4.25%입니다. "
            "SC제일은행 e-그린세이브예금은 기본 3.60%, 최고 4.20%")
    assert got(text) == ("4.25", "최고금리")
    assert got(text, slug="sc-egreen") == ("4.20", "최고금리")


def test_parenthesized_rates_stay_with_each_product():
    text = "예가람저축은행 **핑크스파이더스 V6**(최고 15.00%)나 웰컴저축은행 웰뱅 라이킷(최고 14.00%)"
    assert got(text, kind="savings", slug="yegaram-pink") == ("15.00", "최고금리")
    assert got(text, kind="savings", slug="welcome-likit") == ("14.00", "최고금리")


def test_next_bank_ends_the_product_segment():
    text = "경남은행 오면우대! 하면우대! 정기적금은 최고 연 7.00%, 우리은행 다른적금은 최고 연 9.00%"
    assert got(text, kind="savings", slug="gyeongnam-omyeon") == ("7.00", "최고금리")


def test_table_pairs_columns_with_headers():
    table = ("| 상품 | 기본금리 | 최고금리 | 우대금리 |\n|---|---|---|---|\n"
             "| JB 123 정기예금 | 3.10% | 4.20% | 1.10% |")
    assert got(table) == ("4.20", "최고금리")
    assert got("| 상품 | 6개월 금리 |\n| JB 123 정기예금 | 3.10% |") is None


def test_loan_bank_list_uses_label_earlier_in_line():
    data = genrank.extract({"results": [
        result(genrank.SAVING, "JB 123 정기예금 최고 4.2%"),
        result(genrank.LOAN, "전세대출 평균금리는 하나은행 4.04%, 우리은행 4.31%, NH농협은행 4.79% 순입니다."),
    ]})
    assert data.find("loan", "hana").rate == Decimal("4.04")
    assert data.find("loan", "nonghyup").rate == Decimal("4.79")
    assert data.find("loan", "nonghyup").rate_label == "평균금리"
    unlabeled = genrank.extract({"results": [
        result(genrank.SAVING, "JB 123 정기예금 최고 4.2%"),
        result(genrank.LOAN, "전세대출은 하나은행 4.04%"),
    ]})
    assert unlabeled.find("loan", "hana").origin == "manual"


def test_unlabeled_rate_merges_into_labeled_one():
    data = genrank.extract(payload("JB 123 정기예금 연 4.2%", "JB 123 정기예금 최고 4.20%",
                                   "JB 123 정기예금 최고 5.0%"))
    claim = data.find("deposit", "jeonbuk-123")
    assert (claim.rate, claim.rate_label) == (Decimal("4.2"), "최고금리")
    assert claim.models == ("테스트 모델 0", "테스트 모델 1")


def test_unconfirmed_products_keep_previous_record(tmp_path):
    data = genrank.extract(payload("JB 123 정기예금 최고 4.2%"))
    assert [c.slug for c in data.claims[:2]] == ["jeonbuk-123", "hana"]
    kept = data.find("deposit", "busan-special")
    assert (kept.origin, kept.week) == ("manual", "2026-12-20")
    path = tmp_path / "claims.json"
    genrank.save(data, path)
    assert "busan-special" not in path.read_text(encoding="utf-8")
    assert genrank.load(path).claims == data.claims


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
