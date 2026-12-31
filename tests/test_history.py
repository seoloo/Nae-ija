import json
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import httpx
import pytest
from fastapi.testclient import TestClient

from pipeline import history as pipe
from web import fss, genrank, history
from web.app import app, engraved
from web.claims import BY_KEY
from web.fss import Disclosure, Listing

client = TestClient(app)
NONGHYUP = replace(BY_KEY["loan", "nonghyup"], origin="api", week="2026-12-27")
CATALOG = genrank.Catalog((NONGHYUP,), "2026-12-27", "api")
NH = NONGHYUP.company
SAID = [history.Said("2026-12-27", NH, "가", D("3.65"), "최저금리"),
        history.Said("2026-12-20", NH, "나", D("4.79"), "평균금리"),
        history.Said("2026-12-20", NH, "가", D("3.65"), "최저금리")]


@pytest.fixture(autouse=True)
def fake(monkeypatch, tmp_path):
    monkeypatch.setattr(history, "FILE", tmp_path / "loan_history.json")
    monkeypatch.setattr(fss, "lookup", lambda claim: Disclosure("202612", D("4.58"), D("5.04"), floor=D("3.60")))
    monkeypatch.setattr(genrank, "get_catalog", lambda: CATALOG)


def test_each_answer_is_counted_against_my_rent():
    pipe.write(SAID, history.FILE)
    rows = history.asked(NONGHYUP, CATALOG, 200_000_000, 700_000)
    assert [(r.said.week, r.said.model, r.interest, r.pick) for r in rows] == [
        ("2026-12-27", "가", 608_333, "jeonse"), ("2026-12-20", "가", 608_333, "jeonse"), ("2026-12-20", "나", 798_333, "wolse")]
    text = client.get("/").text
    assert "금리가 나온 AI 답변은 3개" in text and '<span id="asked-jeonse">2</span>' in text and '<span id="asked-wolse">1</span>' in text
    assert "1월 4일 월요일" in text and "섞여 있어" in text


def test_coins_are_the_answers_in_the_first_html():
    pipe.write(SAID, history.FILE)
    text = client.get("/").text
    row = text.split('id="coin-row"')[1].split('data-row="fss"')[0]
    for part in ('data-pick="jeonse"', "최저금리 <strong>3.65%</strong>", "가, 12월 27일 주", "608,333원", NONGHYUP.source):
        assert part in row, part
    piles = [part.split("</p>")[0].count("<i>") for part in row.split('class="coin-pile"')[1:]]
    assert piles == [2, 1]
    assert "AI 답이 갈립니다" in text and 'data-row="ai"' not in text and "답이 뒤집힙니다" not in text.split('id="story"')[1].split("</section>")[0]
    assert "AI 답이 갈리는 월세 <strong>608,333원 ~ 798,333원</strong>" in text
    # 던지는 버튼은 스크립트가 있을 때만 보인다.
    assert 'id="toss" hidden' in text and 'id="my-form" hidden' in text
    data = json.loads(text.split('id="visual-data">')[1].split("</script>")[0])
    assert [(c["interest"], c["rate"], c["week"]) for c in data["coins"]] == [
        (608_333, "3.65", "2026-12-27"), (608_333, "3.65", "2026-12-20"), (798_333, "4.79", "2026-12-20")]


@pytest.mark.parametrize("rent,title,counts", [
    (700_000, "AI 답이 갈립니다", (2, 1, 0)), (800_000, "AI 답이 모두 전세입니다", (3, 0, 0)),
    (600_000, "AI 답이 모두 월세입니다", (0, 3, 0)), (608_333, "AI 답이 갈립니다", (0, 1, 2)), (798_333, "AI 답이 갈립니다", (2, 0, 1))])
def test_tally_counts_answers(rent, title, counts):
    pipe.write(SAID, history.FILE)
    tally = history.tally(history.asked(NONGHYUP, CATALOG, 200_000_000, rent))
    assert (tally.title, (tally.jeonse, tally.wolse, tally.same)) == (title, counts)


def test_all_same_is_not_called_split():
    pipe.write([SAID[0], SAID[2]], history.FILE)
    rows = history.asked(NONGHYUP, CATALOG, 200_000_000, 608_333)
    assert history.tally(rows).title == "전세와 월세가 같습니다" and history.reason(rows) == ""


def test_even_answers_are_called_half():
    pipe.write(SAID[:2], history.FILE)
    assert history.tally(history.asked(NONGHYUP, CATALOG, 200_000_000, 700_000)).title == "AI 답이 반반입니다"


def test_reason_says_only_what_the_answers_show():
    def reason(said, rent=700_000):
        pipe.write(said, history.FILE)
        return history.reason(history.asked(NONGHYUP, CATALOG, 200_000_000, rent))
    assert reason(SAID) == "전세가 나온 답은 모두 최저금리, 월세가 나온 답은 모두 평균금리를 말했습니다."
    mixed = "최저금리와 평균금리가 섞여 있고, 금리가 3.65%부터 4.79%까지 다릅니다."
    assert reason(SAID, 900_000) == reason(SAID, 608_333) == mixed
    average = [replace(SAID[0], label="평균금리", rate=D("4.10")), SAID[1]]
    assert reason(average) == "모두 평균금리를 말했지만 금리가 4.10%부터 4.79%까지 다릅니다."
    assert reason([SAID[0], SAID[2]]) == ""


def test_home_starts_with_the_bank_whose_answers_split_most_evenly(monkeypatch):
    hana = replace(BY_KEY["loan", "hana"], origin="api", week="2026-12-27")
    monkeypatch.setattr(genrank, "get_catalog", lambda: genrank.Catalog((NONGHYUP, hana), "2026-12-27", "api"))
    said = [replace(SAID[0], company=hana.company, model=m, rate=D(r)) for m, r in (("가", "3.00"), ("나", "3.10"), ("다", "6.00"), ("라", "6.10"))]
    pipe.write(SAID + said, history.FILE)
    assert 'data-path="/jeonse/hana/' in client.get("/").text

    def down(claim):
        raise fss.Unavailable("test")
    monkeypatch.setattr(fss, "lookup", down)
    text = client.get("/").text
    assert 'data-path="/jeonse/hana/' in text and "공시를 불러오지 못했습니다" in text and "AI 답이 반반입니다" in text


COUNTS = [history.Counted("2026-12-20", 6, 6, 0), history.Counted("2026-12-27", 6, 5, 0), history.Counted("2026-10-25", 8, 8, 3)]


def test_answers_that_mention_rent_are_counted_in_the_body_only():
    loan = "농협은행 전세대출 최저금리 3.65%, 네이버페이 전월세대출 비교, 청년맞춤형 전월세보증금 대출, 전/월세자금보증"
    links = "전세대출은 은행마다 다릅니다. [2027 전세·월세 전망](https://example.com)\n\n### References\n[0] 월세 3.10%"
    said = [("가", loan), ("나", links), ("다", "금리가 4.2%이면 월세보다 이자가 덜 듭니다."), ("라", "[1] 월세 전망\n월세와 비교해 보세요.")]
    assert pipe.count(said, "2026-12-27") == history.Counted("2026-12-27", 4, 2, 2)


def test_first_screen_says_how_many_answers_left_rent_out():
    pipe.write(SAID, history.FILE, COUNTS)
    silence = history.silence("2026-12-27")
    # 9주보다 오래된 주는 세지 않는다.
    assert (silence.total, silence.rated, silence.rent, len(silence.weeks)) == (12, 11, 0, 2)
    text = client.get("/").text
    assert "AI 답 12개, 월세 비교는 0개" in text.split("<h1>")[1].split("</h1>")[0]
    part = text.split('id="silence"')[1].split("</section>")[0]
    assert "2주 동안 월세와 비교한 답은 없었습니다" in part and history.QUESTION in part and NONGHYUP.source in part
    assert part.count("<i></i>") == 12 and "월세를 말한 답은 0개" in part


def test_an_answer_that_mentions_rent_changes_the_sentence():
    pipe.write(SAID, history.FILE, [history.Counted("2026-12-27", 6, 5, 1)])
    text = client.get("/").text
    assert "월세를 말한 답 1개" in text.split("<h1>")[1].split("</h1>")[0] and "월세와 비교한 답" not in text
    assert "월세를 말한 답은 1개입니다" in text and "없었습니다" not in text.split('id="silence"')[1].split("</section>")[0]


@pytest.mark.parametrize("counts", ["[]", '[{"week": "2026-12-27", "total": 2, "rated": 3, "rent": 0}]', '[{"week": "x"}]', '[{"week": "2026-12-27", "total": "6", "rated": 1, "rent": 0}]', "1"])
def test_missing_or_broken_counts_keep_the_page(counts):
    history.FILE.write_text(f'{{"answers": [], "counts": {counts}}}', encoding="utf-8")
    assert history.silence("2026-12-27") is None
    text = client.get("/").text
    assert 'id="silence"' not in text and "AI가 말한 금리로 정해도 될까?</h1>" in text


def test_rent_is_written_on_the_contract_and_belongs_to_the_form():
    pipe.write(SAID, history.FILE)
    text = client.get("/jeonse/nonghyup/200000000/700000").text
    row = text.split('id="coin-row"')[1].split('data-row="fss"')[0]
    assert text.count('name="rent"') == 1 and 'form="rent-form"' in row and 'value="700,000"' in row and ">70만</text>" in row
    assert '<details class="input-area rent-terms">' in text and 'id="rent-form"' in text
    wrong = client.get("/jeonse", params={"bank": "nonghyup", "loan": "200000000", "rent": "abc"})
    assert wrong.status_code == 422 and 'value="abc"' in wrong.text and '<details class="input-area rent-terms" open>' in wrong.text


@pytest.mark.parametrize("rent,text", [(1, "1원"), (9_999, "9,999원"), (10_000, "1만"), (700_000, "70만"), (723_000, "72.3만"), (521_667, "521,667"),
                                       (40_000_000, "4,000만"), (100_000_000, "1억")])
def test_rent_engraved_on_the_coin(rent, text):
    assert engraved(rent) == text


def test_mixed_rate_note_only_when_kinds_differ():
    pipe.write([SAID[0], SAID[2]], history.FILE)
    text = client.get("/").text
    assert 'id="asked"' in text and "섞여 있어" not in text


def test_old_other_bank_and_future_answers_are_left_out():
    outside = [replace(SAID[0], week=w) for w in ("2026-10-25", "2027-01-03")] + [replace(SAID[0], company="x")]
    pipe.write(SAID + outside + [replace(SAID[0], week="2026-11-01")], history.FILE)
    assert [s.week for s in history.answers(NONGHYUP, CATALOG)] == ["2026-12-27", "2026-12-20", "2026-12-20", "2026-11-01"]


def test_new_week_uses_the_live_claim_until_the_file_is_updated():
    pipe.write(SAID[1:], history.FILE)
    first = history.answers(NONGHYUP, CATALOG)[0]
    assert (first.week, first.model, first.rate) == ("2026-12-27", NONGHYUP.models[0], D("3.65"))


def test_one_answer_or_a_broken_file_shows_no_section():
    assert history.asked(NONGHYUP, CATALOG, 200_000_000, 700_000) == ()
    history.FILE.write_text('{"answers": [{"week": "x"}]}', encoding="utf-8")
    assert history.read_file() == () and 'id="asked"' not in client.get("/").text


def test_check_day_is_the_monday_after_the_next_measurement():
    assert history.next_check("2026-12-27") == date(2027, 1, 4) and history.next_check("2026-12-27").weekday() == 0


def test_repository_file_is_readable_and_keeps_only_ai_claims():
    rows = history.read_file(history.Path(history.__file__).with_name("loan_history.json"))
    assert history.silence(rows[-1].week, history.Path(history.__file__).with_name("loan_history.json")).total > 50
    assert len(rows) > 50 and {tuple(history.to_row(r)) for r in rows} == {("week", "company", "model", "rate", "label")}


def test_answers_become_one_rate_per_bank():
    listing = Listing((), ())
    text = "농협은행 전세대출 최저금리 3.65%\n농협은행 전세대출 평균금리 4.79%"
    assert [(s.model, s.rate, s.label) for s in pipe.read([("가", text)], listing, "2026-12-27")] == [("가", D("4.79"), "평균금리")]
    # 소수점이 없는 어림값과 서로 다른 평균금리는 뺀다.
    assert pipe.read([("가", "농협은행 전세대출 최저금리 3%")], listing, "2026-12-27") == []
    assert pipe.read([("가", "농협은행 전세대출 평균금리 4.79%\n농협은행 전세대출 평균금리 4.68%")], listing, "2026-12-27") == []


def test_fetch_rejects_another_week_without_leaking_the_key(monkeypatch):
    payload = {"week_start": "2026-12-27", "models": [], "responses": []}
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(200, json=payload))
    assert pipe.fetch("secret", "2026-12-27") == []
    with pytest.raises(genrank.Unavailable) as error:
        pipe.fetch("secret", "2026-12-20")
    assert "secret" not in str(error.value)
