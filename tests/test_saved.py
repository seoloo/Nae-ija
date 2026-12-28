"""관심 상품 저장. 저장하는 값에는 공시에서 온 것이 없어야 한다."""

import json
import re
from dataclasses import replace
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from web import fss, genrank
from web.app import app
from web.claims import BY_KEY
from web.fss import Disclosure

client = TestClient(app)
FIELDS = ["kind", "slug", "name", "amount", "rate", "label", "week", "interest"]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(claim):
        raise fss.Unavailable("test")

    monkeypatch.setattr(fss, "lookup", blocked)
    monkeypatch.setattr(genrank, "get_catalog", lambda: genrank.MANUAL)


def stored(html):
    return json.loads(re.search(r'id="saved-data">(.*?)</script>', html, re.S).group(1))


def test_saved_data_holds_no_disclosure_values(monkeypatch):
    monkeypatch.setattr(fss, "lookup", lambda c: Disclosure("202612", Decimal("2.11"), Decimal("3.33"), "조건", "누구나", 300_000))
    data = stored(client.get("/savings/yegaram-pink/1000000").text)
    assert sorted(data) == sorted(FIELDS)
    # 가입 한도를 적용한 금액과 AI 금리로 계산한 이자
    assert (data["amount"], data["rate"], data["label"]) == (300_000, "15.00", "최고금리")
    assert data["interest"] == 247_455
    assert "2.11" not in json.dumps(data) and "3.33" not in json.dumps(data)


def test_script_keeps_only_listed_fields_and_inserts_text_only():
    js = client.get("/static/saved.js").text
    assert "const FIELDS = [" + ", ".join(f'"{f}"' for f in FIELDS) + "];" in js
    assert "nae-ija:saved:v1" in js
    assert js.count("setItem(") == 1 and "list.map(pick)" in js
    for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert unsafe not in js
    for state in ("아직 새 측정이 없습니다", "금리 변화 없음", "금리 종류가 달라 이자 변화는 계산하지 않음",
                  "이번 주 답변에서는 확인되지 않음", "지금 금리를 불러오지 못했습니다"):
        assert state in js


def test_save_button_is_hidden_until_script_runs():
    text = client.get("/deposit/busan-special/10000000").text
    assert 'id="save" hidden>내 기기에 저장' in text
    assert "이 기기에만 저장됩니다." in text
    assert 'id="saved"' not in text
    assert 'id="saved" aria-labelledby="saved-heading" hidden' in client.get("/deposit").text


def test_current_ai_interest(monkeypatch):
    item = replace(BY_KEY["deposit", "busan-special"], rate=Decimal("4.15"), week="2026-12-27", origin="api")
    monkeypatch.setattr(genrank, "get_catalog", lambda: genrank.Catalog((item,), "2026-12-27", "api", True))

    def forbidden(claim):
        raise AssertionError("공시를 조회하면 안 된다")

    monkeypatch.setattr(fss, "lookup", forbidden)
    r = client.get("/ai-interest/deposit/busan-special/10000000")
    assert r.json() == {"rate": "4.15", "rate_label": "최고금리", "week": "2026-12-27", "origin": "api",
                        "stale": True, "interest": 351_090}
    assert r.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("path, status", [
    ("deposit/none/1000", 404), ("none/busan-special/1000", 404),
    ("deposit/busan-special/0", 422), ("deposit/busan-special/abc", 422),
    ("deposit/busan-special/99999999999", 422),
])
def test_ai_interest_errors(path, status):
    assert client.get(f"/ai-interest/{path}").status_code == status


def test_ai_interest_is_blocked_for_robots():
    assert "Disallow: /ai-interest" in client.get("/robots.txt").text
