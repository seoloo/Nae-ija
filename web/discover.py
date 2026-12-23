"""11개 등록 상품 밖에서 이번 주 AI 답변에 나온 상품을 찾는다.

답변에서 상품을 읽고 공시에 연결하는 일은 paste의 규칙을 그대로 쓴다.
공시에서 가져와 남기는 것은 회사 코드, 상품 코드, 권역과 은행 이름뿐이다.
금리, 우대조건, 한도, 기준 월과 답변 원문은 파일이나 전역 변수에 두지 않는다.
"""

import hashlib
import json
import re
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from web import fss, genrank, paste
from web.claims import BANK, CLAIMS, SAVINGS_BANK, Claim

FILE = Path(__file__).with_name("catalog.json")  # pipeline.catalog가 만드는 이번 주 목록
FIELDS = ("kind", "slug", "bank", "product", "rate", "rate_label", "models", "group", "company", "code")
LABELS = ("최고금리", "기본금리", "금리", "평균금리", "최저금리")
BANK_NAMES = {
    "중소기업은행": "기업은행",
    "한국산업은행": "산업은행",
    "한국스탠다드차타드은행": "SC제일은행",
    "아이엠뱅크": "iM뱅크",
}
MAX_NAME = 60  # 저장한 상품 이름(은행+상품)이 100자를 넘지 않게 한다.


def bank_name(official: str) -> str:
    """공시의 회사 이름을 익숙한 은행 이름으로 바꾼다."""
    name = re.sub(r"주식회사|\(주\)|㈜", "", official).strip()
    return BANK_NAMES.get(name, name)


def product_name(written: str, official: str) -> str:
    """답변에 적힌 상품명에서 마크다운 기호와 앞에 겹쳐 적은 은행 이름을 뺀다."""
    name = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", written)
    name = " ".join(re.sub(r"[*`#|\[\]]|__", "", name).split()).strip(" _:-")
    official = re.sub(r"주식회사|\(주\)|㈜", "", official).strip()
    banks = {official, bank_name(official), *paste.BANK_ALIASES.get(official, ())}
    for bank in sorted(banks, key=len, reverse=True):
        rest = name[len(bank):].strip(" _:-")
        if name.startswith(bank) and len(rest) >= 2 and not rest.startswith("의"):
            name = rest
            break
    return name[:MAX_NAME].strip()


def slug(kind: str, company: str, code: str) -> str:
    company = re.sub(r"[^a-z0-9]", "", company.lower())
    return company if kind == "loan" else f"{company}-{hashlib.sha1(code.encode()).hexdigest()[:8]}"


def _plain(name: str) -> str:
    return genrank._normalize(name)


def claims(answers, listing: fss.Listing, week: str) -> tuple[Claim, ...]:
    """(질문, 모델명, 답변)에서 등록 상품이 아닌 상품의 금리 주장을 모은다."""
    registered = {(c.kind, c.company, c.code) for c in CLAIMS}
    said: dict[tuple[str, str, str], dict] = {}  # 상품마다 답변별 주장
    for number, (question, model, text) in enumerate(answers):
        for item in paste.extract(text, listing).items:
            claim = item.claim
            loan = claim.kind == "loan"
            if loan != (question == genrank.LOAN):
                continue
            code = "" if loan else claim.code
            codes = {""} if loan else item.codes or {code}
            if any((claim.kind, claim.company, c) in registered for c in codes):
                continue
            entry = said.setdefault((claim.kind, claim.company, code), {
                "group": claim.group, "official": item.product.bank, "names": set(), "answers": {}})
            names = ("전세대출",) if loan else item.written
            entry["names"] |= {product_name(n, item.product.bank) for n in names}
            entry["answers"].setdefault((number, model), set()).add((claim.rate, claim.rate_label))

    # 판매 채널만 다른 코드가 같은 이름으로 적혔으면 한 상품으로 합친다.
    merged: dict[tuple[str, str, str], list] = {}
    for key, entry in sorted(said.items()):
        names = [n for n in entry["names"] if _plain(n)]
        if not names:
            continue
        name = max(names, key=lambda n: (len(_plain(n)), n.count(" "), n))
        merged.setdefault((key[0], key[1], _plain(name)), []).append((key[2], name, entry))

    found = []
    for (kind, company, _), group in merged.items():
        loan = kind == "loan"
        by_answer: dict[tuple, set] = {}
        for _, _, entry in group:
            for answer, values in entry["answers"].items():
                by_answer.setdefault(answer, set()).update(values)
        candidates: dict[tuple[Decimal, str], set[str]] = {}
        for (_, model), values in by_answer.items():
            value = genrank._answer_claim(values, loan)
            if value and 0 < value[0] <= 30:
                candidates.setdefault(value, set()).add(model)
        if not candidates:
            continue
        (rate, label), models = genrank._pick(candidates, loan)
        # 가장 많은 답변이 가리킨 코드를 대표로 쓴다.
        code, name, entry = max(group, key=lambda g: len(g[2]["answers"]))
        found.append(Claim(
            kind, slug(kind, company, code), bank_name(entry["official"]), name, rate, label,
            tuple(sorted(models)), entry["group"], company, code, week, "api"))
    order = ("deposit", "savings", "loan")
    return tuple(sorted(found, key=lambda c: (order.index(c.kind), c.title, c.slug)))


def find(answers, week: str) -> tuple[tuple[Claim, ...], bool]:
    """공시 전체를 조회해 새 상품을 찾는다. 두 번째 값은 모든 권역을 조회했는지다."""
    listing = fss.lookup_all(True)
    if not listing.products:
        return (), False
    return claims(answers, listing, week), not listing.failed


def to_row(claim: Claim) -> dict:
    row = {name: getattr(claim, name) for name in FIELDS}
    return row | {"rate": str(claim.rate), "models": list(claim.models)}


def from_row(row: dict, week: str, origin: str) -> Claim:
    """파일과 스냅샷의 한 항목. 형식이 다르면 ValueError."""
    values = {name: row[name] for name in FIELDS}
    rate = Decimal(values["rate"])
    texts = [values[name] for name in ("bank", "product")]
    keys = [values[name] for name in ("company", "code")]
    if (values["kind"] not in ("deposit", "savings", "loan")
            or not re.fullmatch(r"[a-z0-9-]{1,60}", values["slug"])
            or values["group"] not in (BANK, SAVINGS_BANK)
            or values["rate_label"] not in LABELS
            or not rate.is_finite() or not 0 < rate <= 30
            or not all(isinstance(t, str) and len(t) <= MAX_NAME for t in texts)
            or not all(isinstance(k, str) and len(k) <= 200 for k in keys)
            or not (values["bank"] and values["product"] and values["company"])
            or not values["models"] or not all(isinstance(m, str) for m in values["models"])):
        raise ValueError("catalog row")
    return Claim(**values | {"rate": rate, "models": tuple(values["models"])},
                 week=date.fromisoformat(week).isoformat(), origin=origin)


def read_file(path: Path | None = None) -> tuple[Claim, ...]:
    """저장해 둔 목록. 없거나 읽을 수 없으면 비어 있다."""
    try:
        data = json.loads((path or FILE).read_text(encoding="utf-8"))
        return tuple(from_row(row, row["week"], "manual") for row in data["claims"])
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, AttributeError):
        return ()


def file_week() -> str:
    """저장해 둔 목록의 가장 최근 측정 주. 목록이 없으면 빈 문자열."""
    return max((c.week for c in read_file()), default="")


def with_file(catalog: genrank.Catalog) -> genrank.Catalog:
    """저장해 둔 상품을 덧붙인다. 최신 주와 같으면 이번 주 상품이고, 아니면 이전 기록이다."""
    have = {(c.kind, c.slug) for c in catalog.claims}
    extras = [c for c in read_file() if (c.kind, c.slug) not in have]
    if not extras:
        return catalog
    current = [replace(c, origin="api") for c in extras
               if catalog.origin == "api" and c.week == catalog.week]
    keys = {(c.kind, c.slug) for c in current}
    confirmed = [c for c in catalog.claims if c.origin == "api"]
    records = [c for c in catalog.claims if c.origin != "api"]
    older = [c for c in extras if (c.kind, c.slug) not in keys]
    return replace(catalog, claims=tuple(confirmed + current + records + older))
