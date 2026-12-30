"""이번 주 발견. 공시 값은 모두 가상이다."""

from dataclasses import replace
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from web import fss, genrank, week
from web.app import DEFAULT_AMOUNT, app
from web.claims import BY_KEY, CLAIMS
from web.fss import Disclosure

client = TestClient(app)
D = Decimal


def claim(kind, slug, rate, label="최고금리"):
    return replace(BY_KEY[kind, slug], rate=D(rate), rate_label=label, week="2026-12-20", origin="api")


def found(low, high="9"):
    return Disclosure("202612", D(low), D(high))


FOUND = {
    "busan-special": found("2.00"),  # AI 4.20: 기본금리보다 높음
    "suhyup-first": found("3.00"),  # AI 3.00: 기본금리와 같음
    "jeonbuk-123": None,  # 공시에 없음
    "sc-egreen": fss.Unavailable("test"),  # 조회 실패
    "hana": found("4.95", "5.17"),
}
API = genrank.Catalog(
    (
        claim("deposit", "busan-special", "4.20"),
        claim("deposit", "suhyup-first", "3.00"),
        claim("deposit", "jeonbuk-123", "4.20"),
        claim("deposit", "sc-egreen", "4.25"),
        claim("loan", "hana", "4.04", "평균금리"),
        BY_KEY["deposit", "jeonbuk-direct"],  # 이번 주에 확인되지 않은 이전 기록
    ),
    "2026-12-20",
    "api",
)
SENTENCE = "이번 주 AI가 말한 예적금 금리 2개 중 1개는 우대조건 없이 받을 수 없습니다."


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    looked = []

    def lookup(c):
        looked.append(c.slug)
        value = FOUND.get(c.slug, found("2.00"))
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(fss, "lookup", lookup)
    monkeypatch.setattr(genrank, "get_catalog", lambda: API)
    return looked


def test_count_leaves_out_failed_missing_loan_and_old_records(fake):
    items = week.rows(API, DEFAULT_AMOUNT)
    assert week.headline(API, items) == SENTENCE
    assert [row.claim.slug for row in items] == ["busan-special", "suhyup-first", "jeonbuk-123", "sc-egreen", "hana"]
    assert "jeonbuk-direct" not in fake


def test_week_page_lists_reasons_and_is_not_stored():
    r = client.get("/week")
    assert r.status_code == 200
    assert r.headers["Cache-Control"] == "no-store"
    for text in (SENTENCE, "공시에서 확인 안 됨", "공시를 불러오지 못해 비교하지 못했습니다", "우대조건 없이 받을 수 있음",
                 "적음", "공시 평균금리 4.95% ~ 5.17%", "/deposit/busan-special/10000000", "GenRank 질문 보기 · 2026-12-20 주"):
        assert text in r.text
    assert r.text.index("부산은행") < r.text.index("수협은행") < r.text.index("하나은행")
    assert "전북은행 JB 다이렉트예금통장" not in r.text


def test_manual_and_stale_catalogs_name_the_week(monkeypatch):
    monkeypatch.setattr(genrank, "get_catalog", lambda: genrank.MANUAL)
    total = sum(c.kind != "loan" and c.slug not in ("jeonbuk-123", "sc-egreen") for c in CLAIMS)
    assert f"2026-12-20 주 기록에서 AI가 말한 예적금 금리 {total}개 중" in client.get("/deposit").text
    assert "이번 주" not in client.get("/week").text.split("<main>")[1]

    monkeypatch.setattr(genrank, "get_catalog", lambda: replace(API, stale=True))
    assert "2026-12-20 주 갱신 전 기록에서 AI가 말한 예적금 금리" in client.get("/deposit").text
    assert "이전에 받은 답변의 금리를 표시합니다" in client.get("/week").text


def test_no_sentence_when_nothing_could_be_compared(monkeypatch):
    def down(c):
        raise fss.Unavailable("test")

    monkeypatch.setattr(fss, "lookup", down)
    assert "지금은 공시와 비교한 예적금 금리가 없습니다" in client.get("/deposit").text
    assert "지금은 공시와 비교한 예적금 금리가 없습니다" in client.get("/week").text


def test_home_shows_finding_in_first_html(fake):
    r = client.get("/deposit")
    assert 'href="/week">이번 주 금리 모두 보기' in r.text
    assert SENTENCE in r.text
    assert "이번 주 AI 금리 2개 중 1개, 조건 없이는 못 받음" in r.text
    section = r.text.split('id="week-finding"')[1].split("</section>")[0]
    # 차이가 없는 상품(수협은행)은 빼고, 금리마다 GenRank 질문 링크와 측정 주를 붙인다.
    assert section.count("<li>") == section.count("GenRank 질문 보기 · 2026-12-20 주") == 1
    assert "부산은행" in section and "공시 기본금리 <strong>2.00%" in section
    # 이번 주 예적금만 한 번씩 조회하고, 고른 상품을 다시 조회하지 않는다.
    assert sorted(fake) == ["busan-special", "jeonbuk-123", "sc-egreen", "suhyup-first"]
    assert 'id="week-finding"' not in client.get("/deposit/busan-special/1000000").text


def test_week_is_in_sitemap():
    assert "<loc>https://nae-ija.vercel.app/week</loc>" in client.get("/sitemap.xml").text


def home_product():
    return client.get("/deposit").text.split('id="share" data-path="')[1].split('"')[0]


def test_home_opens_with_the_largest_gap_this_week(monkeypatch):
    assert home_product() == "/deposit/busan-special/10000000"
    rates = {"busan-special": found("4.00"), "suhyup-first": found("2.90"), "jeonbuk-123": found("2.50"),
             "sc-egreen": fss.Unavailable("test"), "jeonbuk-direct": found("0.10"), "hana": found("9")}

    def lookup(c):
        if isinstance(rates[c.slug], Exception):
            raise rates[c.slug]
        return rates[c.slug]

    monkeypatch.setattr(fss, "lookup", lookup)
    # 이전 기록(jeonbuk-direct)은 차이가 더 커도 고르지 않는다.
    assert home_product() == "/deposit/jeonbuk-123/10000000"


@pytest.mark.parametrize("value", [None, fss.Unavailable("test")])
def test_home_falls_back_when_no_deposit_could_be_compared(monkeypatch, value):
    looked = []

    def lookup(c):
        looked.append(c.slug)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(fss, "lookup", lookup)
    text = client.get("/deposit").text
    assert 'data-path="/deposit/busan-special/10000000"' in text
    assert ("공시에서 확인 안 됨" if value is None else "공시를 불러오지 못했습니다") in text
    assert len(looked) == len(set(looked))


def test_headline_counts_rates_above_the_disclosed_maximum():
    def row(slug, rate, low, high):
        return week.Row(claim("deposit", slug, rate), found(low, high))

    base, above, plain = row("busan-special", "4.20", "2.00", "4.20"), row("jeonbuk-123", "4.30", "3.00", "4.20"), row("suhyup-first", "3.00", "3.00", "3.00")
    assert week.headline(API, [base, above, plain]) == (
        "이번 주 AI가 말한 예적금 금리 3개 중 2개는 우대조건 없이 받을 수 없습니다. 그중 1개는 공시 최고금리보다 높습니다.")
    assert week.headline(API, [plain]) == "이번 주 AI가 말한 예적금 금리 1개는 모두 우대조건 없이 받을 수 있습니다."
    assert week.short_headline(API, [plain]) is None


def test_calendar_reminds_the_evening_before():
    js = client.get("/static/fan.js").text
    for text in ("BEGIN:VALARM", "TRIGGER:-PT4H", '"URL:"+page'):
        assert text in js
