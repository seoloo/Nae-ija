"""붙여 넣은 답변의 금리 추출과 공시 연결. 은행, 상품, 금리는 모두 가상이다."""

import logging
import time
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient

from web import fss, genrank, paste
from web.app import app
from web.claims import BANK, SAVINGS_BANK, Claim
from web.fss import Disclosure, Listing, Product

client = TestClient(app)
D = Decimal


def found(base, top, **kw):
    return Disclosure("202612", D(base), D(top), **kw)


def product(company, bank, name, base="2.0", top="3.0", kind="deposit", code="", group=BANK, disclosure=True):
    return Product(kind, group, company, code or f"{company}:{name}", bank, name,
                   found(base, top) if disclosure else None)


def loan(company, bank):
    return Product("loan", BANK, company, "", bank, "전세대출", found("4.0", "4.5"))


PRODUCTS = (
    product("A", "가람은행", "반짝모아 정기예금", "2.0", "3.0"),
    product("A", "가람은행", "가람 새싹적금", "2.5", "5.0", kind="savings"),
    product("B", "누리은행", "누리한아름예금", "2.2", "3.2"),
    product("B", "누리은행", "갈래예금(영업점)", "2.0", "2.5"),
    product("B", "누리은행", "갈래예금(모바일)", "2.1", "2.9"),
    product("B", "누리은행", "단리없는예금", disclosure=False),
    product("C", "다온저축은행", "정기예금", "3.0", "3.1", group=SAVINGS_BANK),
    product("C", "다온저축은행", "e-정기예금", "3.2", "3.3", group=SAVINGS_BANK),
    product("D", "마루저축은행", "정기예금", "2.8", "2.9", group=SAVINGS_BANK),
    product("D", "마루저축은행", "e-정기예금", "2.9", "3.0", group=SAVINGS_BANK),
    product("E", "주식회사 하나은행", "별빛\n정기예금", "2.0", "2.4"),
    product("F", "하나저축은행", "정기예금", "3.0", "3.4", group=SAVINGS_BANK),
    product("G", "중소기업은행", "든든모아예금", "2.0", "2.6"),
    loan("A", "가람은행"), loan("B", "누리은행"), loan("E", "주식회사 하나은행"),
)
LISTING = Listing(PRODUCTS, ())


def read(text, listing=LISTING):
    return paste.extract(text, listing)


def got(text):
    return [(i.claim.bank, i.claim.product, str(i.claim.rate), i.claim.rate_label) for i in read(text).items]


def reasons(text):
    return [u.reason for u in read(text).unmatched]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(fss, "lookup_all", lambda loan: LISTING)
    monkeypatch.setattr(genrank, "get_catalog", lambda: genrank.Catalog((), "2026-12-20", "manual"))


BANG = [("가람은행", "반짝모아 정기예금", "3.00", "최고금리")]


@pytest.mark.parametrize("text", [
    "가람은행 반짝모아 정기예금은 최고 연 3.00%입니다.",
    "가람은행의 '반짝모아 정기예금' 최고금리는 3.00%예요.",
    "### 1. 가람은행 반짝모아 정기예금\n\n- 가입 기간: 12개월\n- 최고금리: 연 3.00%\n- 우대금리: 1.0%p",
    "**반짝모아 정기예금**\n- **최고금리**: 연 3.00%",
    "| 은행 | 상품 | 최고금리 |\n|---|---|---|\n| 가람은행 | 반짝모아 정기예금 | 3.00% |",
    "은행\t상품\t최고금리\n가람은행\t반짝모아 정기예금\t3.00%",
])
def test_answer_shapes(text):
    assert got(text) == BANG
    assert not read(text).unmatched


def test_base_and_top_rate_are_both_kept():
    item, = read("가람은행 반짝모아 정기예금: 기본 2.0%, 최고 3.0%").items
    assert (item.claim.rate, item.claim.rate_label, item.base_rate) == (D("3.0"), "최고금리", D("2.0"))


def test_same_name_needs_a_bank():
    assert got("다온저축은행 e-정기예금 최고 3.3%") == [("다온저축은행", "e-정기예금", "3.3", "최고금리")]
    assert got("### 마루저축은행\n- e-정기예금: 3.0%") == [("마루저축은행", "e-정기예금", "3.0", "금리")]
    assert got("마루저축은행\n**e-정기예금**\n- 금리: 3.0%") == [("마루저축은행", "e-정기예금", "3.0", "금리")]
    assert got("| 은행 | 상품 | 금리 |\n| 다온저축은행 | 정기예금 | 3.1% |") == [("다온저축은행", "정기예금", "3.1", "금리")]
    assert got("e-정기예금 최고 3.3%") == []
    assert got("다온저축은행 소개\n\n여러 곳이 비슷합니다.\ne-정기예금 최고 3.3%") == []
    assert reasons("정기예금 최고 3.3%") == ["공시에서 확인 안 됨"]


@pytest.mark.parametrize("text", [
    "다온저축은행 다온안심 정기예금 최고 3.9%",
    "다온저축은행 정기예금 플러스 최고 3.9%",
    "새마을금고 정기예금 최고 3.9%",
    "바다저축은행 정기예금 최고 3.9%",
    "바다은행 반짝모아 정기예금 최고 3.9%",
    "누리은행 반짝모아 정기예금 최고 3.9%",
    "### 누리은행\n- 반짝모아 정기예금 최고 3.9%",
    "가람은행과 누리은행의 정기예금은 최고 3.9%",
    "가람은행 반짝모아 정기예금은 종료, 3.9%",
    "| 상품 | 최고금리 |\n| 반짝모아 정기예금, 누리한아름예금 | 3.9% |",
])
def test_unclear_product_is_not_linked(text):
    assert got(text) == []
    assert reasons(text) == ["공시에서 확인 안 됨"]


def test_longest_bank_name_wins():
    assert got("하나저축은행 정기예금 3.4%")[0][0] == "하나저축은행"
    assert got("하나은행 별빛 정기예금 2.4%")[0][:2] == ("하나은행", "별빛 정기예금")
    assert got("IBK기업은행 든든모아예금 2.6%")[0][0] == "중소기업은행"


def test_each_bank_keeps_its_own_rate():
    assert got("다온저축은행 정기예금 3.1%, 마루저축은행 정기예금 2.9%") == [
        ("다온저축은행", "정기예금", "3.1", "금리"), ("마루저축은행", "정기예금", "2.9", "금리")]


def test_channel_variants_use_the_highest_top_rate():
    item, = read("누리은행 갈래예금 최고 2.9%").items
    assert item.by_channel and item.product.found.high == D("2.9")
    assert item.product.name == "갈래예금(모바일)"
    one, = read("누리은행 갈래예금(영업점) 최고 2.5%").items
    assert not one.by_channel and one.product.name == "갈래예금(영업점)"


@pytest.mark.parametrize("rate", ["3~4%", "4%대", "3.0%p", "우대 1.0%", "세후 2.5%", "약 3%"])
def test_vague_and_side_rates_are_skipped(rate):
    assert got(f"가람은행 반짝모아 정기예금 {rate}") == []


@pytest.mark.parametrize("text", [
    "가람은행 반짝모아 정기예금 6개월 최고 3.0%",
    "### 가람은행 반짝모아 정기예금\n- 가입 기간: 24개월\n- 최고금리: 3.0%",
    "### 가람은행 반짝모아 정기예금\n- 최고금리(24개월): 3.0%",
    "| 상품 | 기간 | 최고금리 |\n| 반짝모아 정기예금 | 6개월 | 3.0% |",
    "2년 만기 예금은 3.0%",
])
def test_other_period_is_explained(text):
    assert got(text) == []
    assert reasons(text) == ["12개월 금리가 아니어서 비교하지 않음"]


def test_unlisted_product_ends_the_heading_block():
    text = "### 가람은행 반짝모아 정기예금\n- 최고금리: 3.0%\n\n- 모르는 적금\n- 최고금리: 9.0%"
    assert got(text) == BANG[:0] + [("가람은행", "반짝모아 정기예금", "3.0", "최고금리")]


def test_conflicting_rates_are_not_linked():
    text = "가람은행 반짝모아 정기예금 최고 3.0%\n\n다시 말해 가람은행 반짝모아 정기예금 최고 3.5%"
    assert got(text) == []
    assert set(reasons(text)) == {"답변 안에서 금리가 서로 다름"}


def test_unmatched_lines_are_limited():
    report = read("\n".join(f"모르는 상품{i} " + "가" * 100 + f" {i + 1}.0%" for i in range(8)))
    assert len(report.unmatched) == 5
    assert all(len(u.text) <= 80 for u in report.unmatched)


def test_results_are_limited():
    many = Listing(tuple(product(f"X{i}", f"가상{i}은행", f"고유상품{i}번예금") for i in range(25)), ())
    report = read("\n".join(f"고유상품{i}번예금 3.0%" for i in range(25)), many)
    assert len(report.items) == 20 and report.omitted == 5


def test_loan_is_compared_by_bank():
    assert got("가람은행 전세대출 평균금리 4.2%") == [("가람은행", "전세대출", "4.2", "평균금리")]
    assert [r[0] for r in got("전세대출 평균금리: 가람은행 4.2%, 누리은행 4.3%")] == ["가람은행", "누리은행"]
    assert got("| 은행 | 전세대출 최저금리 |\n| 하나은행 | 3.9% |") == [("하나은행", "전세대출", "3.9", "최저금리")]
    for text in ("가람은행 전세대출 최고 4.2%", "가람은행 대출 평균 4.2%", "전세대출 평균금리 4.2%"):
        assert got(text) == []


@pytest.mark.parametrize("text", [
    "가" * 20_000,
    "1" * 20_000 + "%",
    "1" + " " * 19_000 + "3%",
    "3%" * 10_000,
    "정기예금 " * 4_000 + "3%",
    "가람은행 3% " * 2_000,
    "가람은행 반짝모아 정기예금 " + "*-~" * 6_000 + "3%",
    "\n".join(["다온저축은행 정기예금 3%"] * 1_000),
    "전세 " + "가람은행 " * 3_000 + "3%",
])
def test_long_input_is_fast(text):
    started = time.perf_counter()
    read(text[:20_000])
    assert time.perf_counter() - started < 1


# 화면


def post(text, **amounts):
    return client.post("/check", data={"text": text, **amounts})


def test_form_and_links():
    page = client.get("/check")
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-store"
    assert "붙여 넣은 내용은 저장하지 않습니다" in page.text
    assert 'value="10,000,000"' in page.text and 'value="300,000"' in page.text
    assert "https://nae-ija.vercel.app/check" in client.get("/sitemap.xml").text
    assert "붙여 넣고 확인하기" in client.get("/calc").text or 'href="/check"' in client.get("/calc").text


def test_result_counts_rates_available_without_conditions():
    r = post("가람은행 반짝모아 정기예금 최고 3.0%\n누리은행 누리한아름예금 기본 2.2%")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert "찾은 예적금 금리 2개 중 우대조건 없이 받을 수 있는 금리는 1개입니다." in r.text
    assert "공시 최고금리와 견줌 · 공시와 같음" in r.text
    assert "공시 기본금리와 견줌 · 공시와 같음" in r.text
    assert "84,600원 적습니다" not in r.text  # 최고금리끼리는 차이가 없다
    assert "차이 없음" in r.text
    assert "2026년 12월 공시" in r.text
    assert "틀림" not in r.text and "추천합" not in r.text


def test_base_label_is_compared_with_base_rate():
    r = post("가람은행 반짝모아 정기예금 기본 3.0%", amount_deposit="1,000,000")
    assert "공시 기본금리와 견줌 · 공시와 다름" in r.text
    assert "8,460원 적습니다" in r.text


def test_loan_only_result_has_no_savings_sentence():
    r = post("가람은행 전세대출 평균금리 4.2%")
    assert "찾은 금리는 1개입니다." in r.text
    assert "우대조건 없이" not in r.text


def test_no_twelve_month_disclosure():
    r = post("누리은행 단리없는예금 3.0%")
    assert "12개월 단리 공시가 없어 비교하지 않음" in r.text


def test_genrank_claim_is_shown(monkeypatch):
    claim = Claim("deposit", "sample", "가람은행", "반짝모아 정기예금", D("3.11"), "최고금리", ("시험 모델",),
                  BANK, "A", "A:반짝모아 정기예금")
    monkeypatch.setattr(genrank, "get_catalog", lambda: genrank.Catalog((claim,), "2026-12-20", "manual"))
    r = post("가람은행 반짝모아 정기예금 3.0%")
    assert "시험 모델이 3.11%라고 답함" in r.text and "이전 기록" in r.text
    assert 'href="/deposit/sample/10000000"' in r.text and claim.source in r.text


def test_partial_and_total_failure(monkeypatch):
    monkeypatch.setattr(fss, "lookup_all", lambda loan: Listing(PRODUCTS, (("savings", SAVINGS_BANK),)))
    r = post("가람은행 반짝모아 정기예금 3.0%")
    assert "저축은행 적금 공시를 불러오지 못해" in r.text and "찾은 예적금 금리 1개" in r.text
    monkeypatch.setattr(fss, "lookup_all", lambda loan: Listing((), (("deposit", BANK),)))
    r = post("가람은행 반짝모아 정기예금 3.0%")
    assert "공시를 불러오지 못했습니다" in r.text and "다시 확인" in r.text


def test_disclosure_is_only_requested_when_needed(monkeypatch):
    calls = []
    monkeypatch.setattr(fss, "lookup_all", lambda loan: calls.append(loan) or LISTING)
    r = post("금리 이야기가 없는 글")
    assert not calls and "□%" in r.text
    post("가람은행 반짝모아 정기예금 3.0%")
    post("가람은행 전세대출 평균 4.2%")
    assert calls == [False, True]


def test_limits_and_bad_input():
    for text in ("가" * 20_001, "가" * 40_000):
        r = post(text)
        assert r.status_code == 422 and "20,000자까지" in r.text
    assert post("3%\r\n" * 5_000).status_code == 200
    r = post("가람은행 반짝모아 정기예금 3.0%", amount_deposit="abc")
    assert r.status_code == 422 and "적어 주세요" in r.text
    r = client.post("/check", content="text=%ff", headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 422


def test_pasted_text_and_disclosure_are_escaped(monkeypatch):
    listing = Listing((Product("deposit", BANK, "A", "1", "가람은행", "반짝모아 정기예금",
                               found("2", "3", conditions="<script>c</script>")),), ())
    monkeypatch.setattr(fss, "lookup_all", lambda loan: listing)
    r = post("</textarea><script>x</script> 3%\n가람은행 반짝모아 정기예금 3%")
    assert "<script>x" not in r.text and "<script>c" not in r.text
    assert "&lt;script&gt;x" in r.text


def fake_fss(monkeypatch, fail=()):
    monkeypatch.undo()
    monkeypatch.setenv("FSS_API_KEY", "secret-key")
    monkeypatch.setattr(genrank, "get_catalog", lambda: genrank.Catalog((), "2026-12-20", "manual"))
    seen = []

    def get(url, params, timeout):
        seen.append((url.rsplit("/", 1)[-1], params["topFinGrpNo"], params["pageNo"], timeout))
        assert "financeCd" not in params
        if params["topFinGrpNo"] in fail:
            raise httpx.ConnectError(f"{url}?auth={params['auth']}")
        base = {"fin_co_no": "A", "fin_prdt_cd": f"P{params['pageNo']}", "dcls_month": "202612",
                "kor_co_nm": "가람은행", "fin_prdt_nm": f"쪽{params['pageNo']}번 시험예금"}
        option = {"fin_co_no": "A", "fin_prdt_cd": base["fin_prdt_cd"], "save_trm": "12",
                  "intr_rate_type_nm": "단리", "intr_rate": 2, "intr_rate2": 3}
        return httpx.Response(200, json={"result": {
            "err_cd": "000", "max_page_no": 2, "baseList": [base], "optionList": [option]}})

    monkeypatch.setattr(httpx, "get", get)
    return seen


def test_lookup_all_reads_every_page(monkeypatch):
    seen = fake_fss(monkeypatch)
    listing = fss.lookup_all(False)
    assert len(seen) == 8 and {s[3] for s in seen} == {6}
    assert not listing.failed and len(listing.products) == 8
    assert listing.products[0].found.high == D("3")


def test_text_and_key_are_not_logged_or_shown(monkeypatch, caplog):
    fake_fss(monkeypatch, fail=(SAVINGS_BANK,))
    caplog.set_level(logging.DEBUG)
    r = post("비밀문장 쪽1번 시험예금 3.0%")
    assert r.status_code == 200
    assert "secret-key" not in r.text and "secret-key" not in caplog.text
    assert "비밀문장" not in caplog.text
    assert "저축은행 예금" in r.text


def test_disclosure_is_not_kept_in_module_state(monkeypatch):
    fake_fss(monkeypatch)
    before = {m: set(vars(m)) for m in (fss, paste)}
    post("쪽1번 시험예금 3.0%")
    for module, names in before.items():
        assert set(vars(module)) == names
        assert not any("시험예금" in repr(v) for k, v in vars(module).items() if not k.startswith("__"))
