from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import parse_qs

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from web import fss, genrank, history, jeonse, paste, share, week
from web.claims import WEEK, Claim
from web.compare import MONTHS, compare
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
SAVING_HOME = "/deposit"
DEFAULT_RENT = 700_000
MAX_RENT = 100_000_000
RENT_ERROR = "월세는 1원부터 1억 원까지 숫자로 적어 주세요."
AMOUNT_ERROR = "금액은 1원부터 100억 원까지 숫자로 적어 주세요."
MAX_TEXT = 20_000  # 붙여 넣는 글의 최대 글자 수
MAX_BODY = 250_000  # 한글 2만 자를 폼으로 보낸 크기보다 조금 크게 둔다.
TOO_LONG = "붙여 넣은 글이 너무 깁니다. 20,000자까지 넣어 주세요."
BAD_FORM = "보낸 내용을 읽지 못했습니다. 다시 붙여 넣어 주세요."
NO_STORE = {"Cache-Control": "no-store"}
FSS_SOURCE = {"020000": "은행", "030300": "저축은행"}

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

templates.env.globals.update(site=SITE, week=WEEK, kinds=KINDS, default_amount=DEFAULT_AMOUNT, default_rent=DEFAULT_RENT)


def _number(text: str, low: str, high: str) -> Decimal | None:
    try:
        value = Decimal(text.replace(",", "").strip())
    except InvalidOperation:
        return None
    if not value.is_finite() or not Decimal(low) <= value <= Decimal(high):
        return None
    return value


def _amount(text: str, top: int = MAX_AMOUNT) -> int | None:
    value = _number(text, "1", str(top))
    return None if value is None or value % 1 else int(value)


def _choices(catalog: genrank.Catalog, viewing: Claim | None = None) -> list[tuple[str, str, list[Claim]]]:
    """종류별 선택 목록. 이번 주에 확인한 상품만 넣고, 지금 보는 상품은 이전 기록이어도 넣는다."""
    shown = [c for c in catalog.claims
             if catalog.origin == "manual" or c.origin == catalog.origin or c == viewing]
    groups = [(kind, label, sorted((c for c in shown if c.kind == kind), key=lambda c: c.title.casefold()))
              for kind, (label, _, _) in KINDS.items()]
    return [group for group in groups if group[2]]


def _first(catalog: genrank.Catalog, items: list[week.Row]) -> week.Row:
    """예금·적금 화면의 첫 상품. 이번 주 예금 중 AI가 말한 금리와 공시 기본금리의 이자 차이가 가장 큰 상품.

    비교한 예금이 하나도 없으면 부산은행 특판, 그것도 없으면 예금의 첫 상품을 보여 준다.
    items는 이번 주 예적금을 이미 조회한 결과라 같은 상품을 다시 조회하지 않는다.
    """
    compared = sorted((row for row in items if row.found and row.claim.kind == "deposit"),
                      key=lambda row: row.claim.title.casefold())
    if compared:
        return max(compared, key=lambda row: row.r.gap_low)
    current = [c for c in catalog.claims if c.origin == catalog.origin] or list(catalog.claims)
    busan = next((c for c in current if (c.kind, c.slug) == ("deposit", "busan-special")), None)
    deposits = sorted((c for c in current if c.kind == "deposit"), key=lambda c: c.title.casefold())
    claim = busan or (deposits or current)[0]
    return next((row for row in items if row.claim == claim), None) or week.row(claim, DEFAULT_AMOUNT[claim.kind])


def _compare_page(request: Request, catalog: genrank.Catalog, claim: Claim, amount: int, path: str, error: str = "", typed: str = "",
                  row: week.Row | None = None, finding: dict | None = None):
    row = row or week.row(claim, amount)
    found, failed = row.found, row.reason == week.FAILED
    r = row.r or compare(claim, amount, None)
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
    # 이 기기에 저장할 수 있는 값. 공시 금리와 공시로 계산한 이자는 약관상 넣지 않는다.
    keep = {
        "kind": claim.kind,
        "slug": claim.slug,
        "name": claim.title,
        "amount": r.amount,
        "rate": str(claim.rate),
        "label": claim.rate_label,
        "week": claim.week,
        "interest": r.ai,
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
            "choices": _choices(catalog, claim),
            "week": claim.week,
            "visual": visual,
            "keep": keep,
            "finding": finding,
            # 예금·적금 첫 화면은 사이트 공통 이미지를 쓰고, 공유 버튼은 상품 주소를 보낸다.
            "share_path": f"/{claim.kind}/{claim.slug}/{r.amount}",
            "share_image": "" if path == SAVING_HOME else
                f"/share/{claim.kind}/{claim.slug}/{r.amount}.png?v={claim.week}-{claim.rate}",
            "path": path,
            "error": error,
        },
        status_code=422 if error else 200,
    )


def _jeonse_page(request: Request, catalog: genrank.Catalog, row: week.Row, loan: int, rent: int, path: str,
                 finding: dict | None = None, error: str = "", typed: tuple[str, str] | None = None, state: str = "",
                 checked: tuple[history.Checked, ...] = ()):
    claim, found = row.claim, row.found
    choice = jeonse.choose(claim.rate, found.low if found else None, loan, rent)
    asked = history.asked(claim, catalog, loan, rent)
    said = [item.interest for item in asked]
    pays = [choice.ai] + ([choice.fss] if found else []) + said
    low, high = jeonse.axis(pays, rent)
    # 기록 파일은 새 측정 주보다 늦게 갱신될 수 있어, 집계에 실제로 들어간 마지막 주를 표시한다.
    checked_week = max((item.said.week for item in checked), default="")
    own_path = f"/jeonse/{claim.slug}/{loan}/{rent}"
    current = catalog.origin == "api" and not catalog.stale
    return templates.TemplateResponse(
        request,
        "jeonse.html",
        {
            "path": path,
            "catalog": catalog,
            "week": claim.week,
            "claim": claim,
            "found": found,
            "failed": row.reason == week.FAILED,
            "bank": jeonse.Bank(row, choice),
            "choice": choice,
            "names": jeonse.NAMES,
            "axis": (low, high),
            "asked": asked,
            "tally": history.tally(asked),
            # AI 답과 공시가 모두 있어야 동전과 비교할 수 있다.
            "game": bool(asked and found),
            "checked": history.hits(checked, rent),
            "checked_week": checked_week,
            "checked_weeks": len({item.said.week for item in checked}),
            "checked_banks": len({item.said.company for item in checked}),
            "reason": history.reason(asked),
            # 월세가 이 사이면 AI 답이 전세와 월세로 갈린다.
            "band": ((min(said), max(said)) if min(said) != max(said) else None) if said else choice.band,
            "asked_weeks": history.WEEKS,
            "silence": history.silence(catalog.week),
            "question": history.QUESTION,
            "next_check": history.next_check(catalog.week) if current else None,
            "state": state,
            "canonical": own_path if state else "",
            "loans": next((items for kind, _, items in _choices(catalog, claim) if kind == "loan"), []),
            "typed": typed or (f"{loan:,}", f"{rent:,}"),
            "error": error,
            "finding": finding,
            "visual": {"title": claim.title, "loan": loan, "rent": rent, "ai": choice.ai, "fss": choice.fss,
                       "aiRate": str(claim.rate), "aiLabel": claim.rate_label,
                       "fssRate": str(found.low) if found else None, "base": f"/jeonse/{claim.slug}/{loan}/",
                       "aiMonths": jeonse.by_month(claim.rate, loan),
                       "fssMonths": jeonse.by_month(found.low, loan) if found else None,
                       "slug": claim.slug, "week": catalog.week, "spread": history.spread(asked),
                       "answers": [[item.interest, item.said.label] for item in asked],
                       "checked": [[item.interest, item.official, item.said.label] for item in checked],
                       "rentMax": MAX_RENT, "rentError": RENT_ERROR,
                       "coins": [{"interest": item.interest, "rate": str(item.said.rate), "label": item.said.label,
                                  "model": item.said.model, "week": item.said.week} for item in asked if found]},
            # 이 기기에 저장할 수 있는 값. 공시 금리와 공시로 계산한 이자는 약관상 넣지 않는다.
            "keep": {"kind": "loan", "slug": claim.slug, "name": claim.title, "amount": loan, "rate": str(claim.rate),
                     "label": claim.rate_label, "week": claim.week,
                     "interest": loan_interest(loan, claim.rate, MONTHS), "rent": rent},
            "share_path": own_path,
            "share_image": f"/share{own_path}.png?v={claim.week}-{claim.rate}",
        },
        status_code=422 if error else 200,
    )


def _example_rent(row: week.Row, catalog: genrank.Catalog, loan: int) -> int:
    """첫 화면의 예시 월세. 공시가 없으면 AI 답에 나온 금리의 가운데로 정한다."""
    if row.found:
        return jeonse.example_rent(row.claim.rate, row.found.low, loan)
    rates = [said.rate for said in history.answers(row.claim, catalog)]
    return jeonse.example_rent(min(rates), max(rates), loan) if len(rates) > 1 else jeonse.example_rent(row.claim.rate, None, loan)


def _loan_averages() -> dict:
    try:
        return fss.loan_averages()
    except fss.Unavailable:
        return {}


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    """전세로 갈지 월세로 갈지. AI 답이 가장 고르게 갈린 은행을, 같으면 답이 뒤집히는 구간이 넓은 은행을 먼저 보여 준다."""
    catalog = genrank.get_catalog()
    loan = DEFAULT_AMOUNT["loan"]
    with ThreadPoolExecutor(1) as pool:
        averages = pool.submit(_loan_averages)
        items = week.rows(catalog, DEFAULT_AMOUNT, ("loan",))
    compared = jeonse.banks(items, loan, DEFAULT_RENT)
    if not any(c.kind == "loan" for c in catalog.claims):
        return RedirectResponse(SAVING_HOME, status_code=303)
    # 공시가 있는 은행을 먼저 본다. 공시를 모두 못 불러왔으면 AI 답만으로 고른다.
    known = [bank.row for bank in compared] or sorted(items, key=lambda r: r.claim.origin != catalog.origin)
    if not known:
        claim = next(c for c in catalog.claims if c.kind == "loan")
        known = [week.row(claim, loan)]
    row = max(known, key=lambda r: history.tally(history.asked(r.claim, catalog, loan, _example_rent(r, catalog, loan))).split)
    rent = _example_rent(row, catalog, loan)
    compared = jeonse.banks(items, loan, rent)
    ends = jeonse.axis([value for b in compared for value in (b.choice.ai, b.choice.fss)], rent) if compared else (0, 1)
    finding = {
        "short": jeonse.short_headline(catalog, compared),
        "sentence": jeonse.headline(catalog, compared),
        "banks": compared,
        "flipped": sum(b.choice.flipped for b in compared),
        "axis": ends,
    }
    return _jeonse_page(request, catalog, row, loan, rent, "/", finding,
                        checked=history.checked(catalog, averages.result(), loan))


@app.get("/jeonse")
def jeonse_go(request: Request, bank: str = "", loan: str = "", rent: str = ""):
    """입력 폼을 은행, 대출금, 월세가 담긴 고유 주소로 옮긴다."""
    catalog = genrank.get_catalog()
    claim = catalog.find("loan", bank)
    if claim is None:
        return RedirectResponse("/", status_code=303)
    loan_n, rent_n = _amount(loan), _amount(rent, MAX_RENT)
    if loan_n and rent_n:
        return RedirectResponse(f"/jeonse/{claim.slug}/{loan_n}/{rent_n}", status_code=303)
    return _jeonse_error(request, catalog, claim, loan, rent)


def _jeonse_error(request: Request, catalog: genrank.Catalog, claim: Claim, loan: str, rent: str):
    """잘못 적은 칸은 그대로 두고, 계산은 기본값이나 맞게 적은 값으로 보여 준다."""
    loan_n, rent_n = _amount(loan), _amount(rent, MAX_RENT)
    error = " ".join([AMOUNT_ERROR] * (loan_n is None) + [RENT_ERROR] * (rent_n is None))
    loan_n, rent_n = loan_n or DEFAULT_AMOUNT["loan"], rent_n or DEFAULT_RENT
    return _jeonse_page(request, catalog, week.row(claim, loan_n), loan_n, rent_n,
                        f"/jeonse/{claim.slug}/{loan_n}/{rent_n}", error=error, typed=(loan[:30], rent[:30]))


@app.get("/jeonse/{slug}/{loan}/{rent}", response_class=HTMLResponse)
def jeonse_bank(request: Request, slug: str, loan: str, rent: str):
    catalog = genrank.get_catalog()
    claim = catalog.find("loan", slug)
    if claim is None:
        return templates.TemplateResponse(request, "missing.html", {"path": "/", "choices": _choices(catalog)}, status_code=404)
    loan_n, rent_n = _amount(loan), _amount(rent, MAX_RENT)
    if loan_n is None or rent_n is None:
        return _jeonse_error(request, catalog, claim, loan, rent)
    return _jeonse_page(request, catalog, week.row(claim, loan_n), loan_n, rent_n, f"/jeonse/{slug}/{loan_n}/{rent_n}")


STATES = ("empty", "slow", "error", "old")


@app.get("/state/{name}", response_class=HTMLResponse)
def state_example(request: Request, name: str):
    """빈 결과, 느린 응답, 조회 실패, 갱신 전 화면을 언제든 열어 보는 예시. 실제 안내와 같은 템플릿을 쓴다."""
    catalog = genrank.get_catalog()
    claim = next((c for c in catalog.claims if c.kind == "loan" and c.origin == catalog.origin), None)
    if name not in STATES or claim is None:
        return RedirectResponse("/", status_code=303)
    loan = DEFAULT_AMOUNT["loan"]
    if name == "old":
        catalog = replace(catalog, stale=True)
        row = week.row(claim, loan)
    else:
        row = week.Row(claim, reason=week.MISSING if name == "empty" else week.FAILED)
    return _jeonse_page(request, catalog, row, loan, DEFAULT_RENT, f"/state/{name}", state=name)


@app.get(SAVING_HOME, response_class=HTMLResponse)
def saving_home(request: Request):
    catalog = genrank.get_catalog()
    items = week.rows(catalog, DEFAULT_AMOUNT, ("deposit", "savings"))
    row = _first(catalog, items)
    finding = {
        "short": week.short_headline(catalog, items),
        "sentence": week.headline(catalog, items),
        "rows": week.largest_gaps(items),
    }
    return _compare_page(request, catalog, row.claim, DEFAULT_AMOUNT[row.claim.kind], SAVING_HOME, row=row, finding=finding)


@app.get("/go")
def go(request: Request, product: str = "", amount: str = ""):
    """입력 폼을 상품과 금액이 담긴 고유 주소로 옮긴다."""
    catalog = genrank.get_catalog()
    key = product.split("/", 1)
    claim = catalog.find(*key) if len(key) == 2 else None
    if claim is None:
        return RedirectResponse(SAVING_HOME, status_code=303)
    value = _amount(amount)
    if value is None:
        return _compare_page(
            request, catalog, claim, DEFAULT_AMOUNT[claim.kind], f"/{claim.kind}/{claim.slug}/{DEFAULT_AMOUNT[claim.kind]}", AMOUNT_ERROR, amount
        )
    return RedirectResponse(f"/{claim.kind}/{claim.slug}/{value}", status_code=303)


def _check_page(request: Request, *, text: str = "", amounts: dict | None = None, status: int = 200, **context):
    context = {"error": "", "result": None, "catalog": None} | context
    typed = {kind: f"{value:,}" for kind, value in DEFAULT_AMOUNT.items()} | (amounts or {})
    return templates.TemplateResponse(
        request, "check.html", {"path": "/check", "text": text, "amounts": typed, "max_text": MAX_TEXT} | context,
        status_code=status, headers=NO_STORE,
    )


def _result_row(item: paste.Item, amount: int, catalog: genrank.Catalog) -> dict:
    """비교할 금리 종류에 맞춰 compare()에 넘기고, 화면에 쓸 값을 모은다."""
    claim, found = item.claim, item.product.found
    target, against = found, ""
    if found and claim.kind != "loan":
        if claim.rate_label == "최고금리":
            target, against = replace(found, low=found.high), "최고금리"
        else:
            against = "기본금리"
            if claim.rate_label == "기본금리":
                target = replace(found, high=found.low)
    seen = next((c for c in catalog.claims if (c.kind, c.company, c.code) == (claim.kind, claim.company, claim.code)), None)
    # 예적금은 우대조건 없이 가입할 때(공시 기본금리) 덜 받는 이자를 따로 보여 준다.
    shortfall = compare(claim, amount, found).gap_low if found and claim.kind != "loan" else None
    return {
        "claim": claim, "found": found, "r": compare(claim, amount, target) if found else None,
        "shortfall": shortfall, "against": against, "base_rate": item.base_rate, "by_channel": item.by_channel,
        "seen": seen, "amount": amount,
    }


def _check(text: str, amounts: dict[str, int]) -> dict:
    """공시를 조회해 결과를 만든다. 조회한 값은 이 함수 밖에 남기지 않는다."""
    listing = fss.lookup_all("전세" in text)
    failed = [f"{FSS_SOURCE[group]} {KINDS[kind][0]}" for kind, group in listing.failed]
    if not listing.products and failed:
        return {"result": {"all_failed": True}}
    report = paste.extract(text, listing)
    catalog = genrank.get_catalog() if report.items else None
    rows = [_result_row(item, amounts[item.claim.kind], catalog) for item in report.items]
    savings = [row for row in rows if row["found"] and row["claim"].kind != "loan"]
    return {
        "catalog": catalog,
        "result": {
            "rows": rows, "unmatched": report.unmatched, "omitted": report.omitted, "failed": failed,
            "compared": len(savings),
            "without_conditions": sum(row["claim"].rate <= row["found"].low for row in savings),
        },
    }


async def _read_body(request: Request) -> bytes | None:
    """제한 크기를 넘으면 나머지를 읽지 않고 None."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            return None
    return bytes(body)


@app.get("/check", response_class=HTMLResponse)
def check_form(request: Request):
    return _check_page(request)


@app.post("/check", response_class=HTMLResponse)
async def check(request: Request):
    """붙여 넣은 글은 저장하거나 로그에 남기거나 주소에 넣지 않는다."""
    body = await _read_body(request)
    if body is None:
        return _check_page(request, status=422, error=TOO_LONG)
    try:
        form = {key: values[0] for key, values in parse_qs(
            body.decode("ascii"), keep_blank_values=True, errors="strict", max_num_fields=10).items()}
    except ValueError:
        return _check_page(request, status=422, error=BAD_FORM)
    text = form.get("text", "").replace("\r\n", "\n")
    typed = {kind: form.get(f"amount_{kind}", f"{value:,}")[:30] for kind, value in DEFAULT_AMOUNT.items()}
    page = {"text": text, "amounts": typed}
    if len(text) > MAX_TEXT:
        return _check_page(request, **page, status=422, error=TOO_LONG)
    amounts = {kind: _amount(value) for kind, value in typed.items()}
    if None in amounts.values():
        return _check_page(request, **page, status=422, error=AMOUNT_ERROR, bad_amount=True)
    if not text.strip() or not paste.has_rate(text):
        return _check_page(request, **page, result={"rows": [], "unmatched": [], "failed": []})
    return _check_page(request, **page, **await run_in_threadpool(_check, text, amounts))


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


@app.get("/week", response_class=HTMLResponse)
def week_page(request: Request):
    catalog = genrank.get_catalog()
    items = week.rows(catalog, DEFAULT_AMOUNT)
    return templates.TemplateResponse(
        request,
        "week.html",
        {
            "path": "/week",
            "catalog": catalog,
            "week": catalog.week,
            "period": week.period(catalog),
            "headline": week.headline(catalog, items),
            "savings": [row for row in items if row.claim.kind != "loan"],
            "loans": [row for row in items if row.claim.kind == "loan"],
        },
        headers=NO_STORE,
    )


@app.get("/ai-interest/{kind}/{slug}/{amount}")
def ai_interest(kind: str, slug: str, amount: str):
    """저장한 상품의 지금 AI 금리. 공시는 조회하지 않는다."""
    catalog = genrank.get_catalog()
    claim = catalog.find(kind, slug)
    if claim is None:
        return JSONResponse({"error": "찾는 상품이 없습니다."}, status_code=404, headers=NO_STORE)
    value = _amount(amount)
    if value is None:
        return JSONResponse({"error": AMOUNT_ERROR}, status_code=422, headers=NO_STORE)
    return JSONResponse(
        {
            "rate": str(claim.rate),
            "rate_label": claim.rate_label,
            "week": claim.week,
            "origin": claim.origin,
            "stale": catalog.stale,
            "interest": KINDS[claim.kind][2](value, claim.rate, MONTHS),
        },
        headers=NO_STORE,
    )


@app.get("/share/jeonse/{slug}/{loan}/{rent}.png")
def share_jeonse(slug: str, loan: str, rent: str):
    """전세·월세 공유 이미지. 공시는 조회하지 않고 AI가 말한 값과 넣은 월세만 쓴다."""
    claim = genrank.get_catalog().find("loan", slug)
    if claim is None:
        return PlainTextResponse("찾는 상품이 없습니다.", status_code=404)
    loan_n, rent_n = _amount(loan), _amount(rent, MAX_RENT)
    if loan_n is None or rent_n is None:
        return PlainTextResponse(f"{AMOUNT_ERROR} {RENT_ERROR}", status_code=422)
    png = share.render(
        claim.title,
        f"AI가 말한 {claim.rate_label} {templates.env.filters['rate'](claim.rate)}",
        f"{korean_won(loan_n)} 대출 · 월세 {korean_won(rent_n)}과 비교",
        f"매달 이자 {loan_interest(loan_n, claim.rate, 1):,}원",
        f"출처 GenRank.com · {claim.week} 주 측정",
        question="전세일까 월세일까, 이 금리로 정해도 될까?",
    )
    return Response(png, media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})


@app.get("/share/{kind}/{slug}/{amount}.png")
def share_image(kind: str, slug: str, amount: str):
    """공유 미리보기 이미지. 공시는 조회하지 않고 AI가 말한 값만 넣는다."""
    catalog = genrank.get_catalog()
    claim = catalog.find(kind, slug)
    if claim is None:
        return PlainTextResponse("찾는 상품이 없습니다.", status_code=404)
    value = _amount(amount)
    if value is None:
        return PlainTextResponse(AMOUNT_ERROR, status_code=422)
    rate = templates.env.filters["rate"](claim.rate)
    label = "금리" if claim.rate_label == "금리" else claim.rate_label
    interest = KINDS[claim.kind][2](value, claim.rate, MONTHS)
    money = ("매달 " if claim.kind == "savings" else "") + korean_won(value)
    png = share.render(
        claim.title,
        f"AI가 말한 {label} {rate}",
        f"{money} · AI 금리 기준",
        f"{'1년 내는 이자' if claim.kind == 'loan' else '1년 세후 이자'} {interest:,}원",
        f"출처 GenRank.com · {claim.week} 주 측정",
        question=f"이 금리, 나도 {'빌릴' if claim.kind == 'loan' else '받을'} 수 있을까?",
    )
    return Response(png, media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/health/genrank")
def health_genrank():
    """Diagnose the deployed API connection without returning credentials."""
    return JSONResponse(genrank.diagnostic(), headers={"Cache-Control": "no-store"})


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots():
    return f"User-agent: *\nAllow: /\nDisallow: /go\nDisallow: /jeonse?\nDisallow: /state\nDisallow: /health\nDisallow: /ai-interest\nSitemap: {SITE}/sitemap.xml\n"


@app.get("/sitemap.xml")
def sitemap():
    catalog = genrank.get_catalog()
    paths = ["/", SAVING_HOME, "/week", "/check", "/calc"]
    paths += [f"/jeonse/{c.slug}/{DEFAULT_AMOUNT['loan']}/{DEFAULT_RENT}" for c in catalog.claims if c.kind == "loan"]
    paths += [f"/{c.kind}/{c.slug}/{DEFAULT_AMOUNT[c.kind]}" for c in catalog.claims]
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
        return templates.TemplateResponse(request, "missing.html", {"path": "/", "choices": _choices(catalog)}, status_code=404)
    value = _amount(amount)
    if value is None:
        base = DEFAULT_AMOUNT[kind]
        return _compare_page(request, catalog, claim, base, f"/{kind}/{slug}/{base}", AMOUNT_ERROR, amount)
    return _compare_page(request, catalog, claim, value, f"/{kind}/{slug}/{value}")
