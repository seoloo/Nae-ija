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
SENTENCE = "이번 주 AI가 말한 예적금 금리 2개 중 우대조건 없이 받을 수 있는 금리는 1개입니다."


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
    for text in (SENTENCE, "공시에서 확인 안 됨", "공시를 불러오지 못해 견주지 못했습니다", "우대조건 없이 받을 수 있음",
                 "적음", "공시 평균금리 4.95% ~ 5.17%", "/deposit/busan-special/10000000", "GenRank 질문 보기 · 2026-12-20 주"):
        assert text in r.text
    assert r.text.index("부산은행") < r.text.index("수협은행") < r.text.index("하나은행")
    assert "전북은행 JB 다이렉트예금통장" not in r.text


def test_summary_skips_loans_and_is_not_stored(fake):
    r = client.get("/week/summary")
    assert r.json() == {"sentence": SENTENCE}
    assert r.headers["Cache-Control"] == "no-store"
    assert "hana" not in fake


def test_manual_and_stale_catalogs_name_the_week(monkeypatch):
    monkeypatch.setattr(genrank, "get_catalog", lambda: genrank.MANUAL)
    total = sum(c.kind != "loan" and c.slug not in ("jeonbuk-123", "sc-egreen") for c in CLAIMS)
    sentence = client.get("/week/summary").json()["sentence"]
    assert sentence.startswith(f"2026-12-20 주 기록에서 AI가 말한 예적금 금리 {total}개 중")
    assert "이번 주" not in client.get("/week").text.split("<main>")[1]

    monkeypatch.setattr(genrank, "get_catalog", lambda: replace(API, stale=True))
    assert client.get("/week/summary").json()["sentence"].startswith("2026-12-20 주 갱신 전 기록에서")
    assert "갱신 전 기록을 보여 줍니다" in client.get("/week").text


def test_no_sentence_when_nothing_could_be_compared(monkeypatch):
    def down(c):
        raise fss.Unavailable("test")

    monkeypatch.setattr(fss, "lookup", down)
    assert client.get("/week/summary").json() == {"sentence": None}
    assert "지금은 공시와 견준 예적금 금리가 없습니다" in client.get("/week").text


def test_home_has_link_but_no_server_side_sentence(fake):
    r = client.get("/")
    assert 'href="/week">이번 주 금리 모두 보기' in r.text
    assert '<p id="week-sentence" aria-live="polite"></p>' in r.text
    # 이번 주 예금만 한 번씩 조회하고, 고른 상품을 다시 조회하지 않는다.
    assert sorted(fake) == ["busan-special", "jeonbuk-123", "sc-egreen", "suhyup-first"]
    assert 'id="week-sentence"' not in client.get("/deposit/busan-special/1000000").text


def test_week_is_in_sitemap_and_summary_is_blocked():
    assert "<loc>https://nae-ija.vercel.app/week</loc>" in client.get("/sitemap.xml").text
    assert "Disallow: /week/summary" in client.get("/robots.txt").text


def home_product():
    return client.get("/").text.split('id="share" data-path="')[1].split('"')[0]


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
    text = client.get("/").text
    assert 'data-path="/deposit/busan-special/10000000"' in text
    assert ("공시에서 확인 안 됨" if value is None else "공시를 불러오지 못했습니다") in text
    assert len(looked) == len(set(looked))
