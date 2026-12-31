import json
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import httpx
import pytest
from fastapi.testclient import TestClient

from pipeline import history as pipe
from web import fss, genrank, history
from web.app import app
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
