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
    monkeypatch.setattr(fss, "loan_averages", lambda: {NH: D("4.58"), "0010001": D("4.00")})
    monkeypatch.setattr(genrank, "get_catalog", lambda: CATALOG)


def test_each_answer_is_counted_against_my_rent():
    pipe.write(SAID, history.FILE)
    rows = history.asked(NONGHYUP, CATALOG, 200_000_000, 700_000)
    assert [(r.said.week, r.said.model, r.interest, r.pick) for r in rows] == [
        ("2026-12-27", "가", 608_333, "jeonse"), ("2026-12-20", "가", 608_333, "jeonse"), ("2026-12-20", "나", 798_333, "wolse")]
    text = client.get("/").text
    assert "금리가 나온 AI 답변은 3개" in text and '<span id="asked-jeonse">2</span>' in text and '<span id="asked-wolse">1</span>' in text
    assert "1월 4일 월요일" in text and "섞여 있어" in text


def test_game_starts_without_showing_the_result():
    pipe.write(SAID, history.FILE)
    text = client.get("/").text
    story = text.split('id="story"')[1].split("</section>")[0]
    assert 'data-step="ready"' in story and 'id="coin-row" data-pick="none"' in story and 'id="said-row" data-pick="none"' in story
    assert "3번 중 0번 진행" in story and 'data-row="ai"' not in story and NONGHYUP.source in story and "763,333원" in story
    assert "AI가 동전보다 잘 맞힐까?</h1>" in text and "동전을 던지면 AI 답변이 공개됩니다" in story
    # 던지는 버튼은 스크립트가 있을 때만 보인다. 없으면 월세를 바꾸는 버튼과 답변별 비교를 쓴다.
    assert 'id="toss-one" hidden' in text and 'id="toss" hidden' in text and 'id="my-form" hidden' in text
    assert "이 월세로 비교" in text and 'href="#asked"' in story
    assert "AI 답변의 결과가 갈리는 월세" not in story
    data = json.loads(text.split('id="visual-data">')[1].split("</script>")[0])
    assert [(c["interest"], c["rate"], c["week"]) for c in data["coins"]] == [
        (608_333, "3.65", "2026-12-27"), (608_333, "3.65", "2026-12-20"), (798_333, "4.79", "2026-12-20")]


def test_ai_rates_of_every_bank_are_checked_against_the_disclosure():
    """공시 이자는 763,333원. 월세 70만 원이면 월세가 덜 들고, 최저금리 답은 전세, 평균금리 답은 월세로 나온다."""
    other = [replace(SAID[0], company="0010001", rate=D("3.90")), replace(SAID[0], company="unknown"), replace(SAID[0], week="2026-10-25")]
    pipe.write(SAID + other, history.FILE)
    rows = history.checked(CATALOG, fss.loan_averages(), 200_000_000)
    assert len(rows) == 4 and {row.official for row in rows} == {763_333, 666_667}
    assert history.hits(rows, 700_000) == {"최저금리": (1, 3), "평균금리": (1, 1)}
    assert history.hits(rows, 900_000) == {"최저금리": (3, 3), "평균금리": (1, 1)}
    # 공시로 계산한 이자가 월세와 같으면 같은 쪽으로 세지 않는다.
    assert history.hits(rows, 763_333) == {"최저금리": (1, 3), "평균금리": (0, 1)}
    text = client.get("/").text
    part = text.split('id="facts"')[1].split("</section>")[0]
    assert part.index("AI가 말한 최저금리") < part.index("AI가 말한 평균금리") and "은행 2곳" in part
    # 금리 종류마다 질문 링크와 측정 주가 있다.
    assert part.count('class="facts-name" href="https://www.genrank.com/ko-kr/q/') == 2 and part.count("12월 27일 주까지") == 2
    data = json.loads(text.split('id="visual-data">')[1].split("</script>")[0])
    assert sorted(data["checked"])[0] == [608_333, 763_333, "최저금리"] and len(data["checked"]) == 4


def test_counted_week_is_the_last_week_in_the_file(monkeypatch):
    """새 측정 주가 먼저 나오고 기록 파일이 아직 이전 주이면, 집계에 들어간 주까지만 적는다."""
    pipe.write(SAID, history.FILE)
    newer = genrank.Catalog((replace(NONGHYUP, week="2027-01-03"),), "2027-01-03", "api")
    monkeypatch.setattr(genrank, "get_catalog", lambda: newer)
    part = client.get("/").text.split('id="facts"')[1].split("</section>")[0]
    assert "12월 27일 주까지" in part and "2026-12-27 주까지" in part and "최근 2주 동안" in part
    assert "1월 3일" not in part and "2027-01-03" not in part


def test_page_works_without_the_list_of_averages(monkeypatch):
    def down():
        raise fss.Unavailable("test")
    monkeypatch.setattr(fss, "loan_averages", down)
    pipe.write(SAID, history.FILE)
    text = client.get("/").text
    assert 'id="facts"' not in text and 'id="toss-one"' in text and text.count('id="rent-range"') == 1
    assert "AI 답변의 결과가 갈리는 월세 <strong>608,333원 ~ 798,333원</strong>" in text


@pytest.mark.parametrize("rent,counts", [
    (700_000, (2, 1, 0)), (800_000, (3, 0, 0)), (600_000, (0, 3, 0)), (608_333, (0, 1, 2)), (798_333, (2, 0, 1))])
def test_tally_counts_answers(rent, counts):
    pipe.write(SAID, history.FILE)
    tally = history.tally(history.asked(NONGHYUP, CATALOG, 200_000_000, rent))
    assert (tally.jeonse, tally.wolse, tally.same) == counts


def test_reason_says_only_what_the_answers_show():
    def reason(said, rent=700_000):
        pipe.write(said, history.FILE)
        return history.reason(history.asked(NONGHYUP, CATALOG, 200_000_000, rent))
    assert reason(SAID) == "전세가 나온 답변은 모두 최저금리, 월세가 나온 답변은 모두 평균금리를 말했습니다."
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
    assert 'data-path="/jeonse/hana/' in text and "공시를 불러오지 못했습니다" in text
    # 공시가 없으면 던지지 않고 AI 금리로 계산한 결과만 보여 준다.
    assert 'id="toss-one"' not in text and 'data-row="ai"' in text and text.count('id="rent-range"') == 1


COUNTS = [history.Counted("2026-12-20", 6, 6, 0), history.Counted("2026-12-27", 6, 5, 0), history.Counted("2026-10-25", 8, 8, 3)]


def test_answers_that_mention_rent_are_counted_in_the_body_only():
    loan = "농협은행 전세대출 최저금리 3.65%, 네이버페이 전월세대출 비교, 청년맞춤형 전월세보증금 대출, 전/월세자금보증"
    links = "전세대출은 은행마다 다릅니다. [2027 전세·월세 전망](https://example.com)\n\n### References\n[0] 월세 3.10%"
    said = [("가", loan), ("나", links), ("다", "금리가 4.2%이면 월세보다 이자가 덜 듭니다."), ("라", "[1] 월세 전망\n월세와 비교해 보세요.")]
    assert pipe.count(said, "2026-12-27") == history.Counted("2026-12-27", 4, 2, 2)


def test_answers_without_rent_are_counted():
    pipe.write(SAID, history.FILE, COUNTS)
    silence = history.silence("2026-12-27")
    # 9주보다 오래된 주는 세지 않는다.
    assert (silence.total, silence.rated, silence.rent, len(silence.weeks)) == (12, 11, 0, 2)
    part = client.get("/").text.split('id="facts"')[1].split("</section>")[0]
    assert "2주간 AI 답변 12개 중 월세를 말한 답변은 0개" in part and "질문에도 월세 내용은 없었습니다" in part
    assert history.QUESTION in part and NONGHYUP.source in part


def test_an_answer_that_mentions_rent_changes_the_sentence():
    pipe.write(SAID, history.FILE, [history.Counted("2026-12-27", 6, 5, 1)])
    text = client.get("/").text
    assert "월세를 말한 답변은 1개입니다" in text and "질문에도 월세 내용은 없었습니다" not in text


@pytest.mark.parametrize("counts", ["[]", '[{"week": "2026-12-27", "total": 2, "rated": 3, "rent": 0}]', '[{"week": "x"}]', '[{"week": "2026-12-27", "total": "6", "rated": 1, "rent": 0}]', "1"])
def test_missing_or_broken_counts_keep_the_page(counts):
    history.FILE.write_text(f'{{"answers": [], "counts": {counts}}}', encoding="utf-8")
    assert history.silence("2026-12-27") is None
    text = client.get("/").text
    assert "월세를 말한 답변은" not in text and 'id="story"' in text


def test_rent_field_belongs_to_the_form():
    pipe.write(SAID, history.FILE)
    text = client.get("/jeonse/nonghyup/200000000/700000").text
    row = text.split('class="play"')[1].split("</div>")[0]
    assert text.count('name="rent"') == 1 and 'form="rent-form"' in row and 'value="700,000"' in row
    assert '<details class="input-area rent-terms">' in text and 'id="rent-form"' in text and 'id="facts"' not in text
    wrong = client.get("/jeonse", params={"bank": "nonghyup", "loan": "200000000", "rent": "abc"})
    assert wrong.status_code == 422 and 'value="abc"' in wrong.text and '<details class="input-area rent-terms" open>' in wrong.text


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
