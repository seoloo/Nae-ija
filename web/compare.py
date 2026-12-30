"""AI가 말한 금리와 공시 금리를 같은 금액의 1년 이자로 바꿔 비교한다."""

from dataclasses import dataclass

from web.claims import Claim
from web.fss import Disclosure
from web.interest import deposit_interest, loan_interest, savings_interest

MONTHS = 12
CALC = {"deposit": deposit_interest, "savings": savings_interest, "loan": loan_interest}


@dataclass(frozen=True)
class Comparison:
    amount: int  # 계산에 쓴 금액. 가입 한도를 넘으면 한도로 낮춘다.
    capped: bool
    ai: int
    low: int | None = None
    high: int | None = None
    gap_low: int | None = None
    gap_high: int | None = None
    verdict: str = ""


def _verdict(claim: Claim, found: Disclosure) -> str:
    if claim.kind == "loan":
        if claim.rate_label == "최저금리" and claim.rate < found.low:
            return "최저금리라 공시 평균보다 낮음"
        return "공시 평균 범위 안" if found.low <= claim.rate <= found.high else "공시 평균과 다름"
    if claim.rate == found.low == found.high:
        return "공시와 같음"
    if claim.rate == found.high:
        return "공시 최고금리와 같음"
    if claim.rate == found.low:
        return "공시 기본금리와 같음"
    return "공시와 다름"


def compare(claim: Claim, amount: int, found: Disclosure | None) -> Comparison:
    limit = found.limit if found else None
    used = min(amount, limit) if limit else amount
    calc = CALC[claim.kind]
    ai = calc(used, claim.rate, MONTHS)
    if found is None:
        return Comparison(used, used < amount, ai)
    low, high = calc(used, found.low, MONTHS), calc(used, found.high, MONTHS)
    # 양수면 사용자에게 불리한 차이다. 예적금은 덜 받는 이자, 대출은 더 내는 이자.
    if claim.kind == "loan":
        gap_low, gap_high = low - ai, high - ai
    else:
        gap_low, gap_high = ai - low, ai - high
    return Comparison(used, used < amount, ai, low, high, gap_low, gap_high, _verdict(claim, found))
