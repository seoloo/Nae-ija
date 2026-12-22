"""이자 계산. 금액은 원, 금리는 연 %, 기간은 개월."""

from decimal import ROUND_HALF_UP, Decimal

TAX_RATE = Decimal("0.154")  # 이자소득세 14% + 지방소득세 1.4%


def _won(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _simple(principal: int, rate: Decimal, months: int) -> Decimal:
    return Decimal(principal) * rate / 100 * months / 12


def deposit_interest(principal: int, rate: Decimal, months: int) -> int:
    """정기예금 단리, 세후."""
    return _won(_simple(principal, rate, months) * (1 - TAX_RATE))


def savings_interest(monthly: int, rate: Decimal, months: int) -> int:
    """정액적립식 적금 단리, 세후. 매달 초에 넣는다고 본다."""
    gross = Decimal(monthly) * rate / 100 / 12 * (months * (months + 1) // 2)
    return _won(gross * (1 - TAX_RATE))


def loan_interest(principal: int, rate: Decimal, months: int) -> int:
    """만기일시상환 대출. 원금은 그대로 두고 이자만 낸다."""
    return _won(_simple(principal, rate, months))
