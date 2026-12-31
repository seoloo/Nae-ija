"""금융감독원 금융상품한눈에 조회.

약관상 받은 정보를 저장할 수 없어 화면을 열 때마다 새로 조회한다.
"""

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re

import httpx

from web.claims import BANK, SAVINGS_BANK, Claim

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
    floor: Decimal | None = None  # 전세대출의 공시 최저금리. AI가 말한 최저금리와 같은 종류끼리 비교할 때 쓴다.


def _fetch_page(claim: Claim, page: int = 1) -> dict:
    params = {
        "auth": os.environ.get("FSS_API_KEY", ""),
        "topFinGrpNo": claim.group,
        "pageNo": page,
    }
    if claim.company:  # 비우면 권역 전체를 조회한다.
        params["financeCd"] = claim.company
    if not params["auth"]:
        raise Unavailable("인증키 없음")
    try:
        r = httpx.get(f"{BASE}/{SERVICES[claim.kind]}.json", params=params, timeout=6)
        if r.status_code != 200:
            raise Unavailable("공시 응답 실패")
        result = r.json()["result"]
        code = result["err_cd"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError, ImportError) as e:
        raise Unavailable(type(e).__name__) from None
    if code != "000":
        raise Unavailable("공시 조회 실패")
    return result


_shared: ContextVar[dict | None] = ContextVar("fss_shared", default=None)


@contextmanager
def shared():
    """이 블록 안에서는 같은 권역·회사·종류를 한 번만 조회한다. 블록을 벗어나면 결과를 버린다."""
    token = _shared.set({})
    try:
        yield
    finally:
        _shared.reset(token)


def _fetch(claim: Claim) -> dict:
    memo = _shared.get()
    if memo is None:
        return _fetch_all(claim)
    key = (claim.kind, claim.group, claim.company)
    if key not in memo:
        try:
            memo[key] = _fetch_all(claim)
        except Unavailable as e:
            memo[key] = e
    if isinstance(memo[key], Unavailable):
        raise memo[key]
    return memo[key]


def _fetch_all(claim: Claim) -> dict:
    first = _fetch_page(claim)
    try:
        pages = int(first.get("max_page_no") or 1)
        if not 1 <= pages <= 30:
            raise Unavailable("공시 페이지 수 확인 불가")
        base, options = list(first["baseList"]), list(first["optionList"])
        for page in range(2, pages + 1):
            result = _fetch_page(claim, page)
            base.extend(result["baseList"])
            options.extend(result["optionList"])
        return {"baseList": base, "optionList": options}
    except (KeyError, ValueError, TypeError):
        raise Unavailable("공시 응답 형식") from None


def _rate(value) -> Decimal | None:
    try:
        rate = Decimal(str(value))
        return rate if rate.is_finite() and 0 <= rate <= 100 else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def lookup(claim: Claim) -> Disclosure | None:
    """공시에서 상품을 찾는다. 조회는 됐지만 상품이 없으면 None."""
    result = _fetch(claim)
    try:
        return _lookup(claim, result)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise Unavailable("공시 응답 형식") from None


def _lookup(claim: Claim, result: dict) -> Disclosure | None:
    products = {
        p["fin_prdt_cd"]: p
        for p in result["baseList"]
        if p["fin_co_no"] == claim.company and (not claim.code or p["fin_prdt_cd"] == claim.code)
    }
    if not products:
        return None
    month = max(p["dcls_month"] for p in products.values())
    if not re.fullmatch(r"\d{4}(0[1-9]|1[0-2])", month):
        raise Unavailable("공시 기준 월 확인 불가")
    products = {key: p for key, p in products.items() if p["dcls_month"] == month}
    options = [o for o in result["optionList"] if o["fin_prdt_cd"] in products
               and o.get("fin_co_no", claim.company) == claim.company
               and o.get("dcls_month", month) == month]
    product = next(iter(products.values()))

    if claim.kind == "loan":
        def rates(field: str) -> list[Decimal]:
            values = [_rate(o[field]) for o in options
                      if o["rpay_type_nm"].startswith("만기일시") and o.get(field)]
            return [rate for rate in values if rate is not None]

        average = rates("lend_rate_avg")
        if not average:
            return None
        return Disclosure(month, min(average), max(average), floor=min(rates("lend_rate_min"), default=None))

    # 화면의 계산이 12개월 단리라서 같은 조건의 금리만 쓴다.
    for o in options:
        if str(o["save_trm"]) == "12" and o["intr_rate_type_nm"] == "단리" and o["intr_rate"] is not None:
            low = _rate(o["intr_rate"])
            high = _rate(o["intr_rate2"])
            if low is None or (high is not None and high < low):
                continue
            limit = product.get("max_limit")
            limit = int(limit) if limit is not None else None
            if limit is not None and limit <= 0:
                limit = None
            return Disclosure(
                month=month,
                low=low,
                high=high if high is not None else low,
                conditions=(product.get("spcl_cnd") or "").strip(),
                member=(product.get("join_member") or "").strip(),
                limit=limit,
            )
    return None


# 붙여 넣은 답변을 비교할 때 쓰는 전체 조회. 결과는 그 요청 안에서만 쓰고 남기지 않는다.
SOURCES = (
    ("deposit", BANK), ("deposit", SAVINGS_BANK),
    ("savings", BANK), ("savings", SAVINGS_BANK),
    ("loan", BANK),
)


@dataclass(frozen=True)
class Product:
    kind: str
    group: str
    company: str
    code: str  # 전세대출은 은행 단위라 비운다.
    bank: str
    name: str
    found: Disclosure | None  # 비교할 수 있는 공시가 없으면 None


@dataclass(frozen=True)
class Listing:
    products: tuple[Product, ...]
    failed: tuple[tuple[str, str], ...]  # 조회하지 못한 (종류, 권역)


def _products(kind: str, group: str) -> list[Product]:
    query = Claim(kind, "", "", "", Decimal(0), "", (), group, "")
    result = _fetch(query)
    try:
        base: dict[tuple[str, str], list] = {}
        options: dict[tuple[str, str], list] = {}
        for p in result["baseList"]:
            key = (p["fin_co_no"], "" if kind == "loan" else p["fin_prdt_cd"])
            base.setdefault(key, []).append(p)
        for o in result["optionList"]:
            key = (o["fin_co_no"], "" if kind == "loan" else o["fin_prdt_cd"])
            options.setdefault(key, []).append(o)
        products = []
        for (company, code), rows in base.items():
            claim = Claim(kind, "", "", "", Decimal(0), "", (), group, company, code)
            found = _lookup(claim, {"baseList": rows, "optionList": options.get((company, code), [])})
            name = "전세대출" if kind == "loan" else str(rows[0]["fin_prdt_nm"])
            products.append(Product(kind, group, company, code, str(rows[0]["kor_co_nm"]), name, found))
        return products
    except (KeyError, TypeError, ValueError, AttributeError):
        raise Unavailable("공시 응답 형식") from None


def loan_averages() -> dict[str, Decimal]:
    """은행 코드마다 전세대출 공시 평균금리. 권역 전체를 한 번에 조회하고 저장하지 않는다."""
    return {p.company: p.found.low for kind, group in SOURCES if kind == "loan"
            for p in _products(kind, group) if p.found}


def lookup_all(loan: bool) -> Listing:
    """은행·저축은행 예적금 전체를 동시에 조회한다. loan이면 은행 전세대출도 조회한다."""
    sources = [s for s in SOURCES if loan or s[0] != "loan"]
    products, failed = [], []
    with ThreadPoolExecutor(max_workers=len(sources)) as pool:
        futures = [pool.submit(_products, *source) for source in sources]
        for source, future in zip(sources, futures):
            try:
                products.extend(future.result())
            except Unavailable:
                failed.append(source)
    return Listing(tuple(products), tuple(failed))
