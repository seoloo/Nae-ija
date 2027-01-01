import re
from dataclasses import replace
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from web import fss, genrank, jeonse, week
from web.app import DEFAULT_AMOUNT, app
from web.claims import BY_KEY
from web.fss import Disclosure
from web.interest import loan_interest

client = TestClient(app)
NONGHYUP = replace(BY_KEY["loan", "nonghyup"], origin="api", week="2026-12-27")
WOORI = replace(NONGHYUP, slug="0010001", bank="우리은행", rate=D("4.00"), company="0010001")
HANA = replace(BY_KEY["loan", "hana"], origin="api", week="2026-12-27")
CATALOG = genrank.Catalog((NONGHYUP, WOORI, HANA), "2026-12-27", "api")
# 가상의 공시
FOUND = {
    "nonghyup": Disclosure("202612", D("4.58"), D("5.04"), floor=D("3.60")),
    "0010001": Disclosure("202612", D("4.42"), D("5.82"), floor=D("4.57")),
    "hana": Disclosure("202612", D("4.04"), D("4.04"), floor=D("4.50")),
}


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    looked = []

    def lookup(claim):
        looked.append(claim.slug)
        return FOUND.get(claim.slug)

    monkeypatch.setattr(fss, "lookup", lookup)
    monkeypatch.setattr(genrank, "get_catalog", lambda: CATALOG)
    return looked


def down(claim):
    raise fss.Unavailable("test")


# 계산


def test_answer_flips_only_between_the_two_interests():
    c = jeonse.choose(D("3.65"), D("4.58"), 200_000_000, 700_000)
    assert (c.ai, c.fss, c.band) == (608_333, 763_333, (608_333, 763_333))
    assert (c.ai_pick, c.fss_pick, c.flipped) == ("jeonse", "wolse", True)
    assert c.even == D("4.20")
    assert c.term_gap == loan_interest(200_000_000, D("4.58"), 24) - loan_interest(200_000_000, D("3.65"), 24) == 3_720_000
    assert jeonse.choose(D("3.65"), D("4.58"), 200_000_000, 600_000).ai_pick == "wolse"
    for rent in (600_000, 608_333, 763_333, 800_000):
        assert not jeonse.choose(D("3.65"), D("4.58"), 200_000_000, rent).flipped


def test_answer_also_flips_when_the_ai_rate_is_higher():
    c = jeonse.choose(D("5"), D("4"), 120_000_000, 450_000)
    assert (c.ai_pick, c.fss_pick, c.flipped, c.band) == ("wolse", "jeonse", True, (400_000, 500_000))
    assert c.term_gap == -2_400_000


def test_no_band_when_rates_match_or_disclosure_is_missing():
    assert jeonse.choose(D("4"), D("4"), 120_000_000, 450_000).band is None
    c = jeonse.choose(D("4"), None, 120_000_000, 450_000)
    assert (c.fss, c.band, c.flipped) == (None, None, False)


@pytest.mark.parametrize("ai,average,loan,rent", [
    ("3.65", "4.58", 200_000_000, 700_000),  # 5만 원 단위
    ("4.95", "5.00", 480_000_000, 1_990_000),  # 구간이 좁으면 1만 원 단위
    ("4.00", "4.01", 1_000_000, 3_337),  # 더 좁으면 가운데 값
    ("4.00", None, 120_000_000, 400_000),
])
def test_example_rent(ai, average, loan, rent):
    assert jeonse.example_rent(D(ai), average and D(average), loan) == rent


@pytest.mark.parametrize("values,rent", [([608_333, 763_333], 700_000), ([1], 1), ([600_000], 100_000_000)])
def test_axis_holds_every_value(values, rent):
    low, high = jeonse.axis(values, rent)
    assert low % 10_000 == high % 10_000 == 0 and low < high
    assert high > max(values + [rent])


def test_lowest_rates_are_compared_with_the_disclosed_lowest_only():
    items = week.rows(CATALOG, DEFAULT_AMOUNT, ("loan",))
    compared = jeonse.banks(items, 200_000_000, 700_000)
    assert [b.row.claim.slug for b in compared] == ["nonghyup", "0010001", "hana"]
    # 하나은행은 평균금리라 최저금리와 비교하지 않는다.
    assert [b.below_floor for b in compared] == [False, True, False]
    assert jeonse.headline(CATALOG, compared) == "이번 주 AI가 말한 전세대출 최저금리 2개 중 1개는 은행이 공시한 최저금리보다 낮습니다."
    assert jeonse.headline(CATALOG, compared[2:]) is None


def test_floor_comes_from_bullet_repayment_only():
    option = {"fin_prdt_cd": "a", "rpay_type_nm": "만기일시상환방식", "lend_rate_avg": 4.6, "lend_rate_min": 3.9}
    result = {"baseList": [{"fin_prdt_cd": "a", "fin_co_no": NONGHYUP.company, "dcls_month": "202612"}],
              "optionList": [option, option | {"lend_rate_avg": None, "lend_rate_min": 3.7},
                             option | {"rpay_type_nm": "분할상환방식", "lend_rate_avg": 3.0, "lend_rate_min": 2.0}]}
    found = fss._lookup(NONGHYUP, result)
    assert (found.low, found.high, found.floor) == (D("4.6"), D("4.6"), D("3.7"))


# 화면


def test_home_shows_the_flipped_answer_in_first_html(fake):
    r = client.get("/")
    assert r.status_code == 200
    for text in ('data-state="flipped"', "답이 뒤집힙니다", "608,333원", "763,333원", "700,000원", "4.20%", "3,720,000원",
                 "은행 3곳 중 2곳에서 답이 뒤집힙니다", "이번 주 AI 최저금리 2개 중 1개, 공시 최저보다 낮음",
                 "GenRank 질문 보기", "2026-12-27 주", 'data-path="/jeonse/nonghyup/200000000/700000"'):
        assert text in r.text, text
    assert 'data-row="ai" data-pick="jeonse"' in r.text and 'data-row="fss" data-pick="wolse"' in r.text
    section = r.text.split('id="week-finding"')[1].split("<ul")[1].split("</ul>")[0]
    assert section.count("<li>") == section.count("GenRank 질문 보기 · 2026-12-27 주") == 3
    # 은행마다 한 번만 조회한다.
    assert sorted(fake) == ["0010001", "hana", "nonghyup"]


def test_bank_page_has_its_own_title_image_and_answer():
    r = client.get("/jeonse/0010001/200000000/500000")
    assert "<title>우리은행 전세대출 2억 원, 월세 50만 원과 비교 | 내 이자</title>" in r.text
    assert "/share/jeonse/0010001/200000000/500000.png?v=2026-12-27-4.00" in r.text
    assert "두 금리의 답이 같습니다" in r.text and 'data-state="agreed"' in r.text
    assert "AI가 말한 최저금리는 공시 최저금리보다 낮습니다." in r.text
    assert 'id="week-finding"' not in r.text


def test_missing_and_failed_disclosure_show_the_ai_answer_only(monkeypatch):
    monkeypatch.setitem(FOUND, "nonghyup", None)
    text = client.get("/jeonse/nonghyup/200000000/700000").text
    assert "공시에서 확인 안 됨" in text and 'data-row="fss"' not in text and "608,333원" in text
    monkeypatch.setattr(fss, "lookup", down)
    for path in ("/", "/jeonse/nonghyup/200000000/700000"):
        text = client.get(path).text
        assert "공시를 불러오지 못했습니다" in text and "다시 확인" in text and "AI 금리로만 계산했습니다" in text and "답이 뒤집힙니다" not in text


def test_form_goes_to_its_own_address_or_explains_the_error():
    r = client.get("/jeonse", params={"bank": "nonghyup", "loan": "150,000,000", "rent": "600,000"}, follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (303, "/jeonse/nonghyup/150000000/600000")
    r = client.get("/jeonse", params={"bank": "nonghyup", "loan": "<b>", "rent": "600,000"})
    assert r.status_code == 422 and "금액은 1원부터" in r.text and "월세는 1원부터" not in r.text and "<b>\"" not in r.text
    assert client.get("/jeonse/nonghyup/200000000/0").status_code == 422
    assert client.get("/jeonse/none/200000000/700000").status_code == 404
    assert client.get("/jeonse?bank=none", follow_redirects=False).headers["location"] == "/"


@pytest.mark.parametrize("loan,rent", [("1", "1"), ("10000000000", "100000000"), ("1", "100000000")])
def test_extreme_amounts_render(loan, rent):
    assert client.get(f"/jeonse/nonghyup/{loan}/{rent}").status_code == 200


def test_disclosed_values_are_not_kept_or_shared():
    text = client.get("/jeonse/nonghyup/200000000/700000").text
    saved = text.split('id="saved-data">')[1].split("</script>")[0]
    assert '"rent": 700000' in saved and "4.58" not in saved and "763333" not in saved
    r = client.get("/share/jeonse/nonghyup/200000000/700000.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert client.get("/share/jeonse/none/1/1.png").status_code == 404
    assert client.get("/share/jeonse/nonghyup/0/1.png").status_code == 422


def test_home_without_loans_opens_savings(monkeypatch):
    only = genrank.Catalog((BY_KEY["deposit", "busan-special"],), "2026-12-20", "manual")
    monkeypatch.setattr(genrank, "get_catalog", lambda: only)
    assert client.get("/", follow_redirects=False).headers["location"] == "/deposit"


def test_old_records_name_their_week(monkeypatch):
    monkeypatch.setattr(genrank, "get_catalog", lambda: genrank.MANUAL)
    text = client.get("/").text
    assert "이전 AI 기록으로 비교 중 · 2026-12-20 주" in text and "이번 주의 발견" not in text


def test_every_bank_address_is_in_the_sitemap():
    text = client.get("/sitemap.xml").text
    assert len(re.findall(r"/jeonse/[^/]+/200000000/700000</loc>", text)) == 3 and "/deposit</loc>" in text


def test_page_never_recommends():
    text = re.sub(r"추천이 아닙니다|추천하거나 중개하지 않습니다", "", client.get("/").text)
    assert "추천" not in text and "틀림" not in text and "틀렸" not in text


# 2년 살기


def test_two_years_add_up_month_by_month():
    c = jeonse.choose(D("3.65"), D("4.58"), 200_000_000, 700_000)
    ai, fss_months = jeonse.by_month(D("3.65"), 200_000_000), jeonse.by_month(D("4.58"), 200_000_000)
    assert len(ai) == 25 and ai[0] == fss_months[0] == 0
    assert fss_months[8] - ai[8] == 1_240_000
    assert fss_months[24] - ai[24] == c.term_gap == 3_720_000
    assert c.rent_gap == 18_320_000 - 16_800_000 == 1_520_000
    assert jeonse.choose(D("3.65"), None, 200_000_000, 700_000).rent_gap is None


def test_two_years_are_in_the_first_html_with_the_assumption():
    text = client.get("/").text
    section = text.split('id="years"')[1].split("</section>")[0]
    for part in ("3,720,000원", "월세라면 <b>1,520,000원</b> 덜 냅니다", "공시 평균금리 4.58%가 2년 동안 유지된다고 가정", ">GenRank 2026-12-27 주</a> 최저금리 3.65%입니다"):
        assert part in section, part
    # 버튼은 스크립트가 있을 때만 보인다.
    assert 'id="sign" hidden' in text


def test_rates_link_to_the_question_and_the_bank_page():
    text = client.get("/").text
    assert text.count(NONGHYUP.brand) >= 3 and "/ko-kr/e/nh%EB%86%8D%ED%98%91%EC%9D%80%ED%96%89" in NONGHYUP.brand
    label = text.split('class="row-label"')[1].split("</p>")[0]
    assert NONGHYUP.source in label
    assert replace(NONGHYUP, bank="없는은행").brand == ""


@pytest.mark.parametrize("name,words", [
    ("empty", "공시에서 확인 안 됨"), ("error", "공시를 불러오지 못했습니다"),
    ("slow", "공시 응답이 늦어지고 있습니다"), ("old", "새 AI 답변을 받지 못해"),
])
def test_state_examples_use_the_real_messages(name, words):
    text = client.get(f"/state/{name}").text
    assert words in text and "예시입니다" in text
    assert 'rel="canonical" href="https://nae-ija.vercel.app/jeonse/nonghyup/200000000/700000"' in text
    assert "/state/" not in client.get("/sitemap.xml").text


def test_unknown_state_goes_home():
    assert client.get("/state/none", follow_redirects=False).headers["location"] == "/"
