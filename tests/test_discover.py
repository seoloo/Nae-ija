"""등록 상품 밖의 상품 찾기. 은행, 상품, 금리는 모두 가상이다."""

import json
import re
import threading
import time
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from pipeline import catalog as build
from web import discover, fss, genrank
from web.app import app
from web.claims import BANK, SAVINGS_BANK, BY_KEY, CLAIMS
from web.fss import Disclosure, Listing, Product

client = TestClient(app)
D = Decimal
WEEK, NEXT = "2026-12-20", "2026-12-27"


def product(company, bank, name, kind="deposit", code="", group=BANK):
    return Product(kind, group, company, "" if kind == "loan" else code or f"{company}-{name}", bank, name,
                   Disclosure("202612", D("1.23"), D("9.87"), "비밀 우대조건", "비밀 대상", 777_777))


PRODUCTS = (
    product("900001", "주식회사 가람은행", "반짝모아 정기예금"),
    product("900002", "중소기업은행", "든든모아예금"),
    product("900003", "누리저축은행", "누리 새싹적금", "savings", group=SAVINGS_BANK),
    product("900001", "주식회사 가람은행", "전세대출", "loan"),
    product("0013909", "주식회사 하나은행", "전세대출", "loan"),
    # 등록 상품과 같은 코드
    product("0010017", "부산은행", "더(The) 특판 정기예금", code="01030500560002"),
)
LISTING = Listing(PRODUCTS, ())


def payload(week=WEEK, saving=(), loan=()):
    def result(slug, answers):
        return {
            "question": {"slug": slug}, "week_start": week,
            "models": [{"model_id": i, "name": f"모델 {i}"} for i in range(len(answers))],
            "responses": [{"model_id": i, "week_start": week, "status": "ok", "response_text": t}
                          for i, t in enumerate(answers)],
        }

    return {"results": [result(genrank.SAVING, ["JB 123 정기예금 최고 4.2%", *saving]),
                        result(genrank.LOAN, list(loan) or ["| 은행 | 전세대출 평균금리 |\n| 하나은행 | 4.04% |"])]}


SAVING_ANSWERS = (
    "**가람은행** **반짝모아 정기예금**은 최고 연 3.10%입니다.\n가람은행 전세대출 평균금리 2.00%",
    "가람은행의 반짝모아 정기예금: 최고 3.10%\n부산은행 더(The) 특판 정기예금 최고 9.00%",
    "기업은행 든든모아예금 최고 2.60%\n| 은행 | 상품 | 최고금리 |\n|---|---|---|\n| 누리저축은행 | 누리 새싹적금 | 8.00% |",
)
LOAN_ANSWERS = ("가람은행 전세대출 평균금리 4.40%\n기업은행 든든모아예금 최고 7.00%",)


def answers(saving=SAVING_ANSWERS, loan=LOAN_ANSWERS):
    return genrank.extract(payload(saving=saving, loan=loan)).answers


def extras(week=WEEK):
    return discover.claims(answers(), LISTING, week)


def write_file(rows):
    build.write(rows, discover.FILE)


def serve(monkeypatch, week, listing=LISTING, saving=SAVING_ANSWERS, loan=LOAN_ANSWERS, delay=None):
    """get_catalog이 쓰는 GenRank 응답과 공시 조회를 바꾼다. 조회 횟수를 돌려준다."""
    calls = []

    def lookup_all(_):
        calls.append(1)
        if delay:
            delay.wait(5)
        return listing

    monkeypatch.setenv("GENRANK_API_KEY", "test-key")
    monkeypatch.setenv("GENRANK_SNAPSHOT_PATH", str(discover.FILE.with_name("snapshot.json")))
    monkeypatch.setattr(genrank, "fetch", lambda key: genrank.extract(payload(week, saving, loan)))
    monkeypatch.setattr(genrank, "_expected_week", lambda: week)
    monkeypatch.setattr(fss, "lookup_all", lookup_all)
    return calls


def names(catalog, origin="api"):
    return {c.title for c in catalog.claims if c.origin == origin and (c.kind, c.slug) not in BY_KEY}


NEW = {"가람은행 반짝모아 정기예금", "기업은행 든든모아예금", "누리저축은행 누리 새싹적금", "가람은행 전세대출"}


def test_new_products_merge_models_and_separate_questions():
    found = {(c.kind, c.bank): c for c in extras()}
    assert {c.title for c in found.values()} == NEW
    deposit = found["deposit", "가람은행"]
    assert (deposit.rate, deposit.rate_label, deposit.models) == (D("3.10"), "최고금리", ("모델 1", "모델 2"))
    loan = found["loan", "가람은행"]
    # 예적금 답변의 전세대출 2.00%는 받지 않는다. 전세대출 답변의 예금도 마찬가지다.
    assert (loan.rate, loan.rate_label, loan.models, loan.slug) == (D("4.40"), "평균금리", ("모델 0",), "900001")
    assert found["deposit", "기업은행"].rate == D("2.60")


def test_slugs_are_stable_and_distinct():
    first, second = extras(), extras(NEXT)
    assert [c.slug for c in first] == [c.slug for c in second]
    assert all(re.fullmatch(r"[a-z0-9-]+", c.slug) for c in first)
    assert not {c.slug for c in first} & {c.slug for c in CLAIMS}
    assert discover.slug("deposit", "900001", "A") != discover.slug("deposit", "900001", "B")


def test_registered_products_are_unchanged():
    base = genrank.extract(payload(saving=SAVING_ANSWERS))
    assert not [c for c in extras() if c.company == "0010017"]
    # 등록 상품은 genrank.extract의 결과만 쓴다.
    assert base.find("deposit", "busan-special").rate == D("9.00")
    assert base.find("deposit", "jeonbuk-123").rate == D("4.2")


@pytest.mark.parametrize("written, official, expected", [
    ("**가람은행** 반짝모아 정기예금", "가람은행", "반짝모아 정기예금"),
    ("IBK기업은행 든든모아예금", "중소기업은행", "든든모아예금"),
    ("NH농협은행 큰예금", "농협은행주식회사", "큰예금"),
])
def test_display_names(written, official, expected):
    assert discover.product_name(written, official) == expected
    assert discover.bank_name("한국스탠다드차타드은행") == "SC제일은행"
    assert discover.bank_name("주식회사 카카오뱅크") == "카카오뱅크"


def test_same_week_uses_file_without_full_lookup(monkeypatch):
    write_file(build.merge((), extras(), WEEK))
    calls = serve(monkeypatch, WEEK)
    catalog = genrank.get_catalog()
    assert names(catalog) == NEW and not calls


def test_new_week_looks_up_once_and_stores_allowed_fields_only(monkeypatch):
    write_file(build.merge((), extras(), WEEK))
    calls = serve(monkeypatch, NEXT)
    catalog = genrank.get_catalog()
    genrank.get_catalog()
    assert names(catalog) == NEW and len(calls) == 1 and not catalog.incomplete
    assert catalog.answers == ()

    snapshot = discover.FILE.with_name("snapshot.json")
    stored = json.loads(snapshot.read_text(encoding="utf-8"))
    assert all(set(row) == set(discover.FIELDS) for row in stored["extras"])
    assert set(stored) == {"week", "stale", "claims", "extras"}
    for path in (snapshot, discover.FILE):
        text = path.read_text(encoding="utf-8")
        for secret in ("1.23", "9.87", "비밀", "777", "202612", "입니다"):
            assert secret not in text
    assert genrank.load(snapshot).claims == genrank._cached.claims

    monkeypatch.setattr(genrank, "_cached", None)  # 새로 시작한 서버도 다시 조회하지 않는다.
    assert names(genrank.get_catalog()) == NEW and len(calls) == 1


@pytest.mark.parametrize("listing", [
    Listing((), fss.SOURCES),
    Listing(tuple(p for p in PRODUCTS if p.group == BANK), (("savings", SAVINGS_BANK),)),
])
def test_failed_lookup_is_retried(monkeypatch, listing):
    calls = serve(monkeypatch, NEXT, listing)
    catalog = genrank.get_catalog()
    assert catalog.incomplete and catalog.origin == "api" and not catalog.stale
    assert catalog.find("deposit", "jeonbuk-123").origin == "api"
    assert names(catalog) == (NEW - {"누리저축은행 누리 새싹적금"} if listing.products else set())

    serve_calls = serve(monkeypatch, NEXT)  # 다음 확인 때는 모두 조회된다.
    monkeypatch.setattr(genrank, "_next_check", 0)
    catalog = genrank.get_catalog()
    assert names(catalog) == NEW and not catalog.incomplete and len(calls) == len(serve_calls) == 1


def test_slow_lookup_shows_registered_products_first(monkeypatch):
    release = threading.Event()
    calls = serve(monkeypatch, NEXT, delay=release)
    monkeypatch.setattr(genrank, "SCREEN_SECONDS", 0.2)
    started = time.monotonic()
    catalog = genrank.get_catalog()
    assert time.monotonic() - started < 3
    assert names(catalog) == set() and catalog.find("deposit", "jeonbuk-123")
    assert names(genrank.get_catalog()) == set() and len(calls) == 1
    release.set()
    genrank.wait_for_products(5)
    assert names(genrank.get_catalog()) == NEW and len(calls) == 1


def test_lookup_error_does_not_log_answers(monkeypatch, caplog):
    serve(monkeypatch, NEXT)

    def broken(_):
        raise RuntimeError("secret-answer")

    monkeypatch.setattr(fss, "lookup_all", broken)
    assert genrank.get_catalog().incomplete
    assert "secret-answer" not in caplog.text


def test_merge_keeps_older_weeks_only():
    old = discover.claims(answers(), LISTING, WEEK)
    write_file(build.merge((), old, WEEK))
    rows = build.merge(discover.read_file(), extras(NEXT)[:1], NEXT)
    assert sorted(r["week"] for r in rows) == [WEEK, WEEK, WEEK, NEXT]
    assert len(build.merge(discover.read_file(), old[:1], WEEK)) == 1
    assert set(rows[0]) == set(discover.FIELDS) | {"week"}


def test_older_product_keeps_page_but_leaves_lists(monkeypatch):
    old = extras()
    write_file(build.merge((), old, WEEK))
    serve(monkeypatch, NEXT, saving=("기업은행 든든모아예금 최고 2.70%",), loan=("없음",))
    monkeypatch.setattr(fss, "lookup", lambda claim: None)
    gone = next(c for c in old if c.title == "가람은행 반짝모아 정기예금")
    kept = next(c for c in old if c.bank == "기업은행")

    r = client.get(f"/deposit/{gone.slug}/1000000")
    assert r.status_code == 200
    assert "이번 주 답변에서는 확인되지 않아 2026-12-20 주 기록을 보여 줍니다" in r.text
    assert "가람은행 반짝모아 정기예금 (이전 기록)" in r.text

    text = client.get(f"/deposit/{kept.slug}/1000000").text
    assert f"deposit/{kept.slug}" in text and gone.slug not in text


def test_selection_screen_groups_by_kind(monkeypatch):
    write_file(build.merge((), extras(), WEEK))
    serve(monkeypatch, WEEK)
    monkeypatch.setattr(fss, "lookup", lambda claim: None)
    loan = next(c for c in extras() if c.kind == "loan")

    text = client.get(f"/loan/{loan.slug}/100000000").text
    assert "은행과 상품" in text and 'id="kind-pick" hidden' in text
    assert re.findall(r'name="product-kind" value="(\w+)"', text) == ["deposit", "savings", "loan"]
    assert 'value="loan" autocomplete="off" checked' in text
    titles = re.findall(r'<option value="loan/[^"]+"[^>]*>([^<]+)</option>', text)
    assert titles == sorted(titles, key=str.casefold)
    other = text.split("AI가 말한 다른 금리")[1]
    assert "/deposit/" not in other.split('class="method"')[0] and "이번 주 금리 모두 보기" in other

    missing = client.get("/deposit/none/1000").text
    assert missing.index("<h2>예금</h2>") < missing.index("<h2>적금</h2>") < missing.index("<h2>전세대출</h2>")


def test_week_looks_up_each_bank_once(monkeypatch):
    rows = [c for c in extras() if c.bank == "가람은행"]
    write_file(build.merge((), (*rows, discover.from_row(
        discover.to_row(rows[0]) | {"slug": "900001-second", "code": "x", "product": "둘째예금"}, WEEK, "api")), WEEK))
    serve(monkeypatch, WEEK)
    seen = []

    def fetch_all(claim):
        seen.append((claim.kind, claim.group, claim.company))
        raise fss.Unavailable("test")

    monkeypatch.setattr(fss, "_fetch_all", fetch_all)
    assert client.get("/week").status_code == 200
    assert len(seen) == len(set(seen))
    assert ("deposit", BANK, "900001") in seen
