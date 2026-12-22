"""금융감독원 금융상품한눈에 조회.

약관상 받은 정보를 저장할 수 없어 화면을 열 때마다 새로 조회한다.
"""

import logging
import os
from dataclasses import dataclass
from decimal import Decimal

import httpx

from web.claims import Claim

# httpx는 INFO 로그에 요청 주소를 남기는데, 그 안에 인증키가 들어 있다.
logging.getLogger("httpx").setLevel(logging.WARNING)

BASE = "https://finlife.fss.or.kr/finlifeapi"
SERVICES = {
    "deposit": "depositProductsSearch",
    "savings": "savingProductsSearch",
    "loan": "rentHouseLoanProductsSearch",
}


class Unavailable(Exception):
    """공시를 불러오지 못함. 메시지에 주소나 키를 담지 않는다."""


@dataclass(frozen=True)
class Disclosure:
    month: str
    low: Decimal  # 예적금은 기본금리, 전세대출은 상품별 평균금리 중 가장 낮은 값
    high: Decimal  # 예적금은 최고금리, 전세대출은 상품별 평균금리 중 가장 높은 값
    conditions: str = ""
    member: str = ""
    limit: int | None = None


def _fetch(claim: Claim) -> dict:
    params = {
        "auth": os.environ.get("FSS_API_KEY", ""),
        "topFinGrpNo": claim.group,
        "financeCd": claim.company,
        "pageNo": 1,
    }
    if not params["auth"]:
        raise Unavailable("인증키 없음")
    try:
        r = httpx.get(f"{BASE}/{SERVICES[claim.kind]}.json", params=params, timeout=6)
        result = r.json()["result"]
        code = result["err_cd"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        raise Unavailable(type(e).__name__) from None
    if code != "000":
        raise Unavailable(f"err_cd {code}")
    return result


def _rate(value) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def lookup(claim: Claim) -> Disclosure | None:
    """공시에서 상품을 찾는다. 조회는 됐지만 상품이 없으면 None."""
    result = _fetch(claim)
    products = {
        p["fin_prdt_cd"]: p
        for p in result["baseList"]
        if p["fin_co_no"] == claim.company and (not claim.code or p["fin_prdt_cd"] == claim.code)
    }
    options = [o for o in result["optionList"] if o["fin_prdt_cd"] in products]
    if not products:
        return None
    product = next(iter(products.values()))

    if claim.kind == "loan":
        rates = [
            _rate(o["lend_rate_avg"])
            for o in options
            if o["rpay_type_nm"].startswith("만기일시") and o["lend_rate_avg"]
        ]
        if not rates:
            return None
        return Disclosure(product["dcls_month"], min(rates), max(rates))

    # 화면의 계산이 12개월 단리라서 같은 조건의 금리만 쓴다.
    for o in options:
        if str(o["save_trm"]) == "12" and o["intr_rate_type_nm"] == "단리" and o["intr_rate"] is not None:
            low = _rate(o["intr_rate"])
            return Disclosure(
                month=product["dcls_month"],
                low=low,
                high=_rate(o["intr_rate2"]) or low,
                conditions=(product.get("spcl_cnd") or "").strip(),
                member=(product.get("join_member") or "").strip(),
                limit=product.get("max_limit"),
            )
    return None
