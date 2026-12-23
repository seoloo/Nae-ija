from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from web import fss, genrank
from web.claims import WEEK, Claim
from web.compare import compare
from web.interest import deposit_interest, loan_interest, savings_interest

HERE = Path(__file__).parent
SITE = "https://nae-ija.vercel.app"
FSS_PROBE = "https://finlife.fss.or.kr/finlifeapi/depositProductsSearch.json"
MAX_AMOUNT = 10_000_000_000

KINDS = {
    "deposit": ("예금", "맡길 금액", deposit_interest),
    "savings": ("적금", "매달 넣을 금액", savings_interest),
    "loan": ("전세대출", "빌릴 금액", loan_interest),
}
DEFAULT_AMOUNT = {"deposit": 10_000_000, "savings": 300_000, "loan": 200_000_000}
AMOUNT_ERROR = "금액은 1원부터 100억 원까지 숫자로 적어 주세요."

app = FastAPI(title="내 이자", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


def korean_won(n: int) -> str:
    """10000000 -> 1,000만 원. 만 원 단위로 떨어지지 않으면 숫자를 그대로 쓴다."""
    if n < 10_000 or n % 10_000:
        return f"{n:,}원"
    eok, man = divmod(n // 10_000, 10_000)
    return " ".join([f"{eok:,}억"] * bool(eok) + [f"{man:,}만"] * bool(man)) + " 원"


templates.env.filters["won"] = lambda n: f"{n:,}원"
templates.env.filters["rate"] = lambda r: f"{r:.{max(2, -r.normalize().as_tuple().exponent)}f}%"
templates.env.filters["kwon"] = korean_won
templates.env.globals.update(site=SITE, week=WEEK, kinds=KINDS, default_amount=DEFAULT_AMOUNT)


def _number(text: str, low: str, high: str) -> Decimal | None:
    try:
        value = Decimal(text.replace(",", "").strip())
    except InvalidOperation:
        return None
    if not value.is_finite() or not Decimal(low) <= value <= Decimal(high):
        return None
    return value


def _amount(text: str) -> int | None:
    value = _number(text, "1", str(MAX_AMOUNT))
    return None if value is None or value % 1 else int(value)


def _compare_page(request: Request, catalog: genrank.Catalog, claim: Claim, amount: int, path: str, error: str = "", typed: str = ""):
    found, failed = None, False
    try:
        found = fss.lookup(claim)
    except fss.Unavailable:
        failed = True
    r = compare(claim, amount, found)
    visual = {
        "ai": r.ai,
        "low": r.low if found else r.ai,
        "high": r.high if found else r.ai,
        "lowRate": str(found.low if found else claim.rate),
        "highRate": str(found.high if found else claim.rate),
        "kind": claim.kind,
        "title": claim.title,
        "amount": r.amount,
        "aiRate": str(claim.rate),
        "checked": found is not None,
    }
    return templates.TemplateResponse(
        request,
        "compare.html",
        {
            "claim": claim,
            "typed": typed or f"{amount:,}",
            "found": found,
            "failed": failed,
            "r": r,
            "catalog": catalog,
            "claims": catalog.claims,
            "week": claim.week,
            "visual": visual,
            "path": path,
            "error": error,
        },
        status_code=422 if error else 200,
    )


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    catalog = genrank.get_catalog()
    claim = catalog.claims[0]
    return _compare_page(request, catalog, claim, DEFAULT_AMOUNT[claim.kind], "/")


@app.get("/go")
def go(request: Request, product: str = "", amount: str = ""):
    """입력 폼을 상품과 금액이 담긴 고유 주소로 옮긴다."""
    catalog = genrank.get_catalog()
    key = product.split("/", 1)
    claim = catalog.find(*key) if len(key) == 2 else None
    if claim is None:
        return RedirectResponse("/", status_code=303)
    value = _amount(amount)
    if value is None:
        return _compare_page(
            request, catalog, claim, DEFAULT_AMOUNT[claim.kind], f"/{claim.kind}/{claim.slug}/{DEFAULT_AMOUNT[claim.kind]}", AMOUNT_ERROR, amount
        )
    return RedirectResponse(f"/{claim.kind}/{claim.slug}/{value}", status_code=303)


@app.get("/calc", response_class=HTMLResponse)
def calculator(
    request: Request,
    kind: str = "deposit",
    amount: str = "10,000,000",
    months: str = "12",
    ai_rate: str = "4.20",
    checked_rate: str = "2.10",
):
    if kind not in KINDS:
        kind = "deposit"
    amount_n = _amount(amount)
    months_n = _number(months, "1", "480")
    ai_n = _number(ai_rate, "0", "100")
    checked_n = _number(checked_rate, "0", "100")

    errors = []
    if amount_n is None:
        errors.append(AMOUNT_ERROR)
    if months_n is None or months_n % 1:
        errors.append("기간은 1개월부터 480개월까지 숫자로 적어 주세요.")
    if ai_n is None or checked_n is None:
        errors.append("금리는 0부터 100까지 숫자로 적어 주세요.")

    result = None
    if not errors:
        calc = KINDS[kind][2]
        ai_won = calc(amount_n, ai_n, int(months_n))
        checked_won = calc(amount_n, checked_n, int(months_n))
        result = {"ai": ai_won, "checked": checked_won, "gap": checked_won - ai_won}

    return templates.TemplateResponse(
        request,
        "calc.html",
        {
            "kind": kind,
            "amount": amount,
            "months": months,
            "ai_rate": ai_rate,
            "checked_rate": checked_rate,
            "errors": errors,
            "result": result,
            "path": "/calc",
        },
        status_code=422 if errors else 200,
    )


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/health/genrank")
def health_genrank():
    """Diagnose the deployed API connection without returning credentials."""
    from fastapi.responses import JSONResponse
    return JSONResponse(genrank.diagnostic(), headers={"Cache-Control": "no-store"})


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots():
    return f"User-agent: *\nAllow: /\nDisallow: /go\nDisallow: /health\nSitemap: {SITE}/sitemap.xml\n"


@app.get("/sitemap.xml")
def sitemap():
    catalog = genrank.get_catalog()
    paths = ["/", "/calc"] + [f"/{c.kind}/{c.slug}/{DEFAULT_AMOUNT[c.kind]}" for c in catalog.claims]
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + "".join(
        f"<url><loc>{SITE}{path}</loc></url>" for path in paths
    ) + "</urlset>"
    return Response(xml, media_type="application/xml")


@app.get("/health/fss")
def health_fss():
    """배포한 서버에서 금융감독원 API까지 닿는지만 본다. 키는 쓰지 않는다."""
    try:
        r = httpx.get(FSS_PROBE, params={"topFinGrpNo": "020000", "pageNo": 1}, timeout=8)
        code = r.json()["result"]["err_cd"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError, ImportError) as e:
        return {"reachable": False, "error": type(e).__name__}
    return {"reachable": True, "err_cd": code}


# 고정 주소보다 뒤에 두어야 /health/fss 같은 주소를 가로채지 않는다.
@app.get("/{kind}/{slug}/{amount}", response_class=HTMLResponse)
def product(request: Request, kind: str, slug: str, amount: str):
    catalog = genrank.get_catalog()
    claim = catalog.find(kind, slug)
    if claim is None:
        return templates.TemplateResponse(request, "missing.html", {"path": "/", "claims": catalog.claims}, status_code=404)
    value = _amount(amount)
    if value is None:
        base = DEFAULT_AMOUNT[kind]
        return _compare_page(request, catalog, claim, base, f"/{kind}/{slug}/{base}", AMOUNT_ERROR, amount)
    return _compare_page(request, catalog, claim, value, f"/{kind}/{slug}/{value}")
