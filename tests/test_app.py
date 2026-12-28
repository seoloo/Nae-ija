import re
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient

from web import fss, genrank
from web.app import app, korean_won
from web.claims import BY_KEY, CLAIMS
from web.compare import compare
from web.fss import Disclosure
from web.interest import deposit_interest, loan_interest, savings_interest

client = TestClient(app)
D = Decimal
BUSAN = BY_KEY["deposit", "busan-special"]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """테스트가 실제 API나 로컬 스냅샷에 의존하지 않게 막는다."""

    def blocked(claim):
        raise fss.Unavailable("test")

    monkeypatch.setattr(fss, "lookup", blocked)
    monkeypatch.setattr(genrank, "get_catalog", lambda: genrank.MANUAL)


def disclose(monkeypatch, found):
    monkeypatch.setattr(fss, "lookup", lambda claim: found)


# 이자 계산


def test_interest():
    assert deposit_interest(10_000_000, D("4.25"), 12) == 359_550
    assert loan_interest(200_000_000, D("3.65"), 12) == 7_300_000
    # 월 10만 원, 12개월, 연 4%: 세전 26,000원
    assert savings_interest(100_000, D("4"), 12) == 21_996


def test_korean_won():
    assert korean_won(10_000_000) == "1,000만 원"
    assert korean_won(200_000_000) == "2억 원"
    assert korean_won(123_450_000) == "1억 2,345만 원"
    assert korean_won(1_234_567) == "1,234,567원"


# 비교


def test_deposit_gap_is_ai_rate_against_base_rate():
    r = compare(BUSAN, 10_000_000, Disclosure("202612", D("2.1"), D("4.2")))
    assert (r.ai, r.low, r.gap_low) == (355_320, 177_660, 177_660)
    assert r.gap_high == 0
    assert r.verdict == "공시 최고금리와 같음"


def test_amount_is_capped_at_product_limit():
    r = compare(BY_KEY["savings", "yegaram-pink"], 1_000_000, Disclosure("202612", D("4"), D("15"), limit=300_000))
    assert r.capped and r.amount == 300_000


def test_loan_gap_is_a_range():
    r = compare(BY_KEY["loan", "hana"], 200_000_000, Disclosure("202612", D("4.95"), D("5.17")))
    assert (r.gap_low, r.gap_high) == (1_820_000, 2_260_000)
    assert r.verdict == "공시 평균과 다름"


def test_lowest_loan_rate_is_not_called_wrong():
    r = compare(BY_KEY["loan", "nonghyup"], 200_000_000, Disclosure("202612", D("4.58"), D("5.04")))
    assert r.verdict == "최저금리라 공시 평균보다 낮음"


def test_claim_addresses_are_unique():
    assert len(BY_KEY) == len(CLAIMS)


# 공시 조회


def fake_api(monkeypatch, payload):
    monkeypatch.undo()
    monkeypatch.setenv("FSS_API_KEY", "secret-key")

    def get(url, params, timeout):
        return httpx.Response(200, json={"result": payload})

    monkeypatch.setattr(httpx, "get", get)


def option(**kw):
    return {"fin_prdt_cd": BUSAN.code, "save_trm": "12", "intr_rate_type_nm": "단리", "intr_rate": 2.1, "intr_rate2": 4.2} | kw


def test_lookup_uses_twelve_month_simple_rate(monkeypatch):
    product = {"fin_co_no": BUSAN.company, "fin_prdt_cd": BUSAN.code, "dcls_month": "202612", "spcl_cnd": "조건", "max_limit": None}
    options = [option(save_trm="6", intr_rate=1.7), option(intr_rate_type_nm="복리", intr_rate=9), option()]
    fake_api(monkeypatch, {"err_cd": "000", "baseList": [product], "optionList": options})
    found = fss.lookup(BUSAN)
    assert (found.low, found.high, found.conditions) == (D("2.1"), D("4.2"), "조건")


def test_lookup_returns_none_when_product_is_gone(monkeypatch):
    fake_api(monkeypatch, {"err_cd": "000", "baseList": [], "optionList": []})
    assert fss.lookup(BUSAN) is None


def test_lookup_failure_does_not_leak_key(monkeypatch):
    fake_api(monkeypatch, {"err_cd": "010"})
    with pytest.raises(fss.Unavailable) as e:
        fss.lookup(BUSAN)
    assert "secret-key" not in str(e.value)


# 화면


def test_home_shows_gap_and_sources(monkeypatch):
    monkeypatch.setattr(genrank, "get_catalog", lambda: genrank.Catalog((BUSAN,), BUSAN.week, "manual"))
    disclose(monkeypatch, Disclosure("202612", D("2.1"), D("4.2"), "신규고객 1.40%p"))
    r = client.get("/deposit")
    assert r.status_code == 200
    for text in ("177,660원", "신규고객 1.40%p", "출처: GenRank.com", "금융상품통합비교공시시스템(금융감독원) 금융회사 상품정보"):
        assert text in r.text
    source = r.text.index('class="source-caption"')
    assert r.text.index('class="claim-rate"') < source < r.text.index('class="conditions"')
    assert r.text.count('class="source-caption"') == 1
    assert f'href="{BUSAN.source}">GenRank 질문 보기' in r.text[source:r.text.index('class="conditions"')]


@pytest.mark.parametrize("claim", CLAIMS, ids=lambda c: c.slug)
def test_every_product_page_works_without_disclosure(claim):
    r = client.get(f"/{claim.kind}/{claim.slug}/1000000")
    assert r.status_code == 200
    assert "공시를 불러오지 못했습니다" in r.text


def test_missing_product_in_disclosure_is_explained(monkeypatch):
    disclose(monkeypatch, None)
    assert "공시에서 확인 안 됨" in client.get("/deposit/busan-special/1000000").text


def test_form_moves_to_product_address():
    r = client.get("/go?product=loan/hana&amount=200,000,000", follow_redirects=False)
    assert r.headers["location"] == "/loan/hana/200000000"


@pytest.mark.parametrize("amount", ["abc", "0", "-1", "NaN", "1.5", "99999999999"])
def test_bad_amount_is_explained(amount):
    r = client.get("/go", params={"product": "deposit/busan-special", "amount": amount})
    assert r.status_code == 422
    assert "적어 주세요" in r.text


def test_unknown_product_is_404():
    assert client.get("/deposit/none/1000").status_code == 404


def test_health_is_not_shadowed_by_product_address():
    assert client.get("/health").json() == {"ok": True}


def test_genrank_health_reports_catalog_without_key():
    r = client.get("/health/genrank")
    assert r.status_code == 200
    assert r.json()["origin"] == "manual"
    assert r.json()["claims"] == len(CLAIMS)
    assert r.headers["Cache-Control"] == "no-store"


def test_sitemap_and_robots():
    assert "https://nae-ija.vercel.app/deposit/busan-special/10000000" in client.get("/sitemap.xml").text
    assert "Sitemap: https://nae-ija.vercel.app/sitemap.xml" in client.get("/robots.txt").text


def test_live_catalog_is_rendered_not_manual_rate(monkeypatch):
    from dataclasses import replace
    item = replace(BUSAN, rate=D("3.12"), models=("API 테스트 모델",))
    catalog = genrank.Catalog((item,), "2026-12-20", "api")
    monkeypatch.setattr(genrank, "get_catalog", lambda: catalog)
    response = client.get("/deposit")
    assert response.status_code == 200
    assert "3.12%" in response.text
    assert "API 테스트 모델" in response.text
    assert "이전 AI 기록으로 비교 중" not in response.text


def test_disclosure_text_is_escaped(monkeypatch):
    disclose(monkeypatch, Disclosure("202612", D("2.1"), D("4.2"), "<script>x</script>"))
    assert "<script>" not in client.get("/deposit").text


# 직접 계산


def test_calculator_input_changes_result():
    r = client.get("/calc?kind=deposit&amount=10,000,000&months=12&ai_rate=4.25&checked_rate=4.05")
    assert "16,920원" in r.text
    assert "더 적습니다" in r.text


@pytest.mark.parametrize("q", ["amount=abc", "amount=0", "amount=NaN", "months=1.5", "ai_rate=101", "ai_rate="])
def test_calculator_bad_input_is_explained(q):
    r = client.get(f"/calc?{q}")
    assert r.status_code == 422
    assert "적어 주세요" in r.text


def test_calculator_input_is_escaped():
    assert "<script>" not in client.get("/calc", params={"amount": "<script>"}).text


# 이번 주 미확인 상품, 출처 링크, 안내


def plain(html):
    """줄바꿈 방지용 span을 걷어낸다."""
    return re.sub(r"</?span[^>]*>", "", html)


def api_catalog(monkeypatch):
    from dataclasses import replace
    item = replace(BUSAN, rate=D("3.12"), week="2026-12-27", origin="api")
    claims = (item,) + tuple(c for c in CLAIMS if c.slug != BUSAN.slug)
    monkeypatch.setattr(genrank, "get_catalog", lambda: genrank.Catalog(claims, "2026-12-27", "api"))


def test_unconfirmed_product_page_shows_record_week(monkeypatch):
    api_catalog(monkeypatch)
    r = client.get("/deposit/suhyup-first/1000000")
    assert r.status_code == 200
    assert "이번 주 답변에서는 확인되지 않아 2026-12-20 주 기록을 보여 줍니다" in r.text
    confirmed = plain(client.get("/deposit/busan-special/1000000").text)
    assert "이번 주 답변에서는 확인되지 않아" not in confirmed
    assert "GenRank API 응답" in confirmed
    assert "GenRank 질문 보기 · 2026-12-27 주" in confirmed
    # 이전 기록은 지금 보는 상품일 때만 선택 목록에 넣는다.
    assert 'value="deposit/suhyup-first"' not in confirmed
    assert "수협은행 Sh첫만남우대예금 (이전 기록)" in r.text


def test_every_rate_has_a_question_link():
    text = plain(client.get("/deposit/busan-special/1000000").text)
    # 다른 금리는 같은 종류만 보여 주고, 보고 있는 상품의 링크가 하나 더 있다.
    assert text.count("GenRank 질문 보기 · 2026-12-20 주") == sum(c.kind == "deposit" for c in CLAIMS)
    assert "이전 기록" in text


def test_retry_link_only_when_disclosure_fails(monkeypatch):
    link = '<a href="/deposit/busan-special/1000000">다시 확인</a>'
    assert link in client.get("/deposit/busan-special/1000000").text
    disclose(monkeypatch, None)
    assert link not in client.get("/deposit/busan-special/1000000").text


def test_missing_product_page_offers_other_products():
    r = client.get("/deposit/none/1000")
    assert r.status_code == 404
    assert 'href="/deposit/busan-special/10000000"' in r.text


def test_share_image_alt_names_product_and_amount():
    text = client.get("/deposit/busan-special/10000000").text
    assert 'og:image:alt" content="부산은행 더(The) 특판 정기예금 1,000만 원, AI가 말한 이자 355,320원' in text


def test_scenarios_are_radios_and_single_rate_has_plain_heading(monkeypatch):
    disclose(monkeypatch, Disclosure("202612", D("2.1"), D("4.2")))
    text = client.get("/deposit").text
    assert 'role="radiogroup"' in text and 'aria-checked="true"' in text and "aria-pressed" not in text
    disclose(monkeypatch, Disclosure("202612", D("4.2"), D("4.2")))
    text = client.get("/deposit").text
    assert '<h2 id="condition-heading">공시 금리</h2>' in text and "radiogroup" not in text


def test_client_script_guards_submit_and_note_grouping():
    js = client.get("/static/fan.js").text
    for text in ("공시 확인 중", "pageshow", "paintNotes", "prefers-reduced-motion"):
        assert text in js
    text = client.get("/loan/hana/200000000").text
    assert "그림 1개는" in text
    assert 0 < text.count('class="note-slot') <= 10


def test_banknote_slots_use_server_amounts_and_a_fractional_gap(monkeypatch):
    found = Disclosure("202612", D("3.9"), D("4.2"))
    disclose(monkeypatch, found)
    expected = compare(BUSAN, 10_000_000, found)
    text = client.get("/deposit/busan-special/10000000").text
    slots = re.findall(r'class="note-slot" data-start="(\d+)" data-capacity="(\d+)" data-empty="\w+" style="--capacity:[^;]+;--filled:([^"]+)"', text)
    assert slots
    capacities = [int(capacity) for _, capacity, _ in slots]
    assert sum(capacities) == expected.ai
    assert sum(int(capacity) * float(fill) for _, capacity, fill in slots) == pytest.approx(expected.low)
    assert [int(start) for start, _, _ in slots] == [sum(capacities[:i]) for i in range(len(slots))]
    assert sum(float(fill) < 1 for _, _, fill in slots) == 1
    assert '빈 자리 · 못 받는 이자' in text
    assert text.index('id="gap-value"') < text.index('id="sc"') < text.index('class="conditions"')


@pytest.mark.parametrize(("amount", "expected_rows"), [
    (6_000_000, [3, 2]),
    (7_500_000, [3, 3]),
    (9_000_000, [4, 3]),
    (10_000_000, [4, 4]),
])
def test_banknote_rows_are_balanced_on_the_server(monkeypatch, amount, expected_rows):
    disclose(monkeypatch, Disclosure("202612", D("3.6"), D("4.2")))
    text = client.get(f"/deposit/busan-special/{amount}").text
    rows = re.findall(r'<div class="note-row">(.*?)</div>', text, re.S)
    assert [row.count('class="note-slot') for row in rows] == expected_rows
    assert sum(expected_rows) == text.count('class="note-slot')


# 오만 원권 안내


def test_small_interest_is_not_shown_as_zero_notes():
    # 100만 원, 4.20% 예금의 세후 이자는 35,532원이다.
    text = client.get("/deposit/busan-special/1000000").text
    assert "오만 원권 한 장보다 적은 <strong>35,532원</strong>" in text
    assert ">0장<" not in text
    assert "오만 원권 <strong>7장</strong>" in client.get("/deposit/busan-special/10000000").text
    assert "오만 원권 한 장보다 적은 " in client.get("/static/fan.js").text
