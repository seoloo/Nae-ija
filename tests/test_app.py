from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from web.app import app
from web.interest import deposit_interest, loan_interest, savings_interest

client = TestClient(app)


def test_interest():
    assert deposit_interest(10_000_000, Decimal("4.25"), 12) == 359_550
    assert loan_interest(200_000_000, Decimal("3.65"), 12) == 7_300_000
    # 월 10만 원, 12개월, 연 4%: 세전 26,000원
    assert savings_interest(100_000, Decimal("4"), 12) == 21_996


def test_home_shows_example_with_source():
    r = client.get("/")
    assert r.status_code == 200
    assert "2,280,000원" in r.text
    assert "출처: GenRank.com" in r.text


def test_input_changes_result():
    r = client.get("/?kind=deposit&amount=10,000,000&months=12&ai_rate=4.25&checked_rate=4.05")
    assert "16,920원" in r.text
    assert "더 적습니다" in r.text
    assert "농협은행" not in r.text


@pytest.mark.parametrize("q", ["amount=abc", "amount=0", "amount=NaN", "months=1.5", "ai_rate=101", "ai_rate="])
def test_bad_input_is_explained(q):
    r = client.get(f"/?{q}")
    assert r.status_code == 422
    assert "적어 주세요" in r.text


def test_input_is_escaped():
    assert "<script>" not in client.get("/", params={"amount": "<script>"}).text
