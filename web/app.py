from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from web.interest import deposit_interest, loan_interest, savings_interest

HERE = Path(__file__).parent
FSS_PROBE = "https://finlife.fss.or.kr/finlifeapi/depositProductsSearch.json"

KINDS = {
    "loan": ("전세대출", "빌릴 금액", loan_interest),
    "deposit": ("예금", "맡길 금액", deposit_interest),
    "savings": ("적금", "매달 넣을 금액", savings_interest),
}

app = FastAPI(title="내 이자", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.filters["won"] = lambda n: f"{n:,}원"


def _number(text: str, low: str, high: str) -> Decimal | None:
    try:
        value = Decimal(text.replace(",", "").strip())
    except InvalidOperation:
        return None
    if not value.is_finite() or not Decimal(low) <= value <= Decimal(high):
        return None
    return value


@app.get("/", response_class=HTMLResponse)
def home(
    request: Request,
    kind: str = "loan",
    amount: str = "200,000,000",
    months: str = "12",
    ai_rate: str = "3.65",
    checked_rate: str = "4.79",
):
    if kind not in KINDS:
        kind = "loan"
    amount_n = _number(amount, "1", "10000000000")
    months_n = _number(months, "1", "480")
    ai_n = _number(ai_rate, "0", "100")
    checked_n = _number(checked_rate, "0", "100")

    errors = []
    if amount_n is None or amount_n % 1:
        errors.append("금액은 1원부터 100억 원까지 숫자로 적어 주세요.")
    if months_n is None or months_n % 1:
        errors.append("기간은 1개월부터 480개월까지 숫자로 적어 주세요.")
    if ai_n is None or checked_n is None:
        errors.append("금리는 0부터 100까지 숫자로 적어 주세요.")

    result = None
    if not errors:
        calc = KINDS[kind][2]
        ai_won = calc(int(amount_n), ai_n, int(months_n))
        checked_won = calc(int(amount_n), checked_n, int(months_n))
        result = {"ai": ai_won, "checked": checked_won, "gap": checked_won - ai_won}

    return templates.TemplateResponse(
        request,
        "home.html",
        {
            "kinds": KINDS,
            "kind": kind,
            "amount": amount,
            "months": months,
            "ai_rate": ai_rate,
            "checked_rate": checked_rate,
            "errors": errors,
            "result": result,
            "is_example": not request.query_params,
        },
        status_code=422 if errors else 200,
    )


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/health/fss")
def health_fss():
    """배포한 서버에서 금융감독원 API까지 닿는지만 본다. 키는 쓰지 않는다."""
    try:
        r = httpx.get(FSS_PROBE, params={"topFinGrpNo": "020000", "pageNo": 1}, timeout=8)
        code = r.json()["result"]["err_cd"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        return {"reachable": False, "error": type(e).__name__}
    return {"reachable": True, "err_cd": code}
