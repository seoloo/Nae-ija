"""GenRank 최신 주 응답에서 확인 가능한 상품·금리 주장만 추출한다.

원문은 메모리에서만 처리하고 캐시는 구조화된 주장만 포함한다.
공시와 달리 AI 주장은 주 단위로 갱신되므로 매 화면에서 API를 호출하지 않는다.
"""
from concurrent.futures import Future, wait
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import json
import logging
import os
import re
import tempfile
import threading
import time
import unicodedata

import httpx

from web.claims import BY_KEY, CLAIMS, WEEK, Claim

API = "https://www.genrank.com/api/v2/questions/results"
SAVING = "financial-banks-transactional-general"
LOAN = "financial-loans-transactional-general-2"
CHECK_SECONDS = 21600  # 확인한 결과를 다시 보지 않는 시간
RETRY_SECONDS = 900
SCREEN_SECONDS = 6  # 새 상품을 찾느라 화면이 기다리는 최대 시간
RATE = re.compile(r"(?<![\d.])([0-9]{1,2}(?:\.[0-9]{1,4})?)\s*%(?!\s*[pP])")
# 범위, 어림값, 가산폭은 상품의 금리로 읽지 않는다.
DASH = r"(?:[~～–—〜-]|에서|부터)"
RANGE_BEFORE = re.compile(rf"\d\s*%?\**\s*{DASH}\s*(?:연\s*)?\**\s*$")
RANGE_AFTER = re.compile(rf"\**\s*{DASH}\s*(?:연\s*)?\**\s*\d")
VAGUE_AFTER = re.compile(r"\**(?:대|\s*(?:초반|중반|후반|이상|내외|안팎|가량|포인트))")
EXTRA_BEFORE = re.compile(
    r"(?:약|세후|(?<!최고 )(?<!최고)(?:우대|가산|추가)(?:금리|이율)?|(?:중도\s*해지|만기\s*후)\s*(?:금리|이율)?)"
    r"(?:는|은|가|이)?\s*[:：]?\s*(?:연\s*|최대\s*)?\**\s*$")
BANK_NAME = re.compile(r"[가-힣A-Za-z]+(?:은행|뱅크)")
LABELS = (("최고", "최고금리"), ("기본", "기본금리"), ("평균", "평균금리"), ("최저", "최저금리"))
ALIASES = {
    "busan-special": ("더특판정기예금", "더the특판정기예금"),
    "suhyup-first": ("sh첫만남우대예금", "첫만남우대예금"),
    "jeonbuk-123": ("jb123정기예금", "123정기예금"),
    "sc-egreen": ("e그린세이브예금",),
    "jeonbuk-direct": ("jb다이렉트예금통장", "jb다이렉트예금"),
    "gyeongnam-omyeon": ("오면우대하면우대정기적금", "오면우대하면우대적금"),
    "yegaram-pink": ("핑크스파이더스v6적금", "핑크스파이더스v6"),
    "welcome-likit": ("웰뱅라이킷적금", "웰뱅라이킷"),
    "kdb-free": ("kdb자유적금",),
    "hana": ("하나은행",),
    "nonghyup": ("농협은행",),
}


@dataclass(frozen=True)
class Catalog:
    claims: tuple[Claim, ...]
    week: str
    origin: str
    stale: bool = False
    incomplete: bool = False  # 새 상품을 다 찾지 못했다. 다음 확인 때 다시 찾는다.
    # 새 상품을 찾는 동안만 쓰는 (질문, 모델명, 답변 원문). 캐시와 파일에는 남기지 않는다.
    answers: tuple[tuple[str, str, str], ...] = field(default=(), compare=False, repr=False)

    def find(self, kind: str, slug: str) -> Claim | None:
        return next((c for c in self.claims if (c.kind, c.slug) == (kind, slug)), None)


class Unavailable(Exception):
    """인증키·원문·응답 내용은 오류에 넣지 않는다."""


MANUAL = Catalog(tuple(CLAIMS), WEEK, "manual")
_lock = threading.Lock()
_cached: Catalog | None = None
_next_check = 0.0
_last_error: str | None = None
_job: tuple[str, Future] | None = None  # 새 상품을 찾는 작업의 (측정 주, 결과)
_logger = logging.getLogger(__name__)


def _normalize(value: str) -> str:
    return re.sub(r"[^가-힣a-z0-9]", "", unicodedata.normalize("NFKC", value).lower())


def _locate(line: str) -> tuple[str, list[int]]:
    """기호와 공백을 뺀 문자열과, 그 각 글자의 원문 위치를 함께 돌려준다."""
    chars, positions = [], []
    for index, char in enumerate(line):
        for part in _normalize(char):
            chars.append(part)
            positions.append(index)
    return "".join(chars), positions


def _mentions(line: str, loan: bool) -> list[tuple[int, int, str]]:
    """줄에 나온 상품 별칭의 (원문 시작, 원문 끝, slug). 겹치면 긴 별칭을 쓴다."""
    text, positions = _locate(line)
    found = []
    for claim in CLAIMS:
        if (claim.kind == "loan") != loan:
            continue
        for alias in ALIASES[claim.slug]:
            for match in re.finditer(re.escape(alias), text):
                found.append((positions[match.start()], positions[match.end() - 1] + 1, claim.slug))
    picked = []
    for item in sorted(found, key=lambda m: (m[0], -m[1])):
        if not picked or item[0] >= picked[-1][1]:
            picked.append(item)
    return picked


def _label_in(text: str) -> str:
    """text에서 가장 뒤에 나온 금리 종류."""
    position, label = max((text.rfind(word), label) for word, label in LABELS)
    return label if position >= 0 else ""


def _other_period(text: str) -> bool:
    """12개월이 아닌 기간이 적혀 있는가."""
    return (any(int(m) != 12 for m in re.findall(r"(\d+)\s*개월", text))
            or re.search(r"(?<!\d)(?:[2-9]|10)\s*년", text) is not None)


def _rates(text: str):
    """text의 (숫자 앞 구간, 금리). 범위·어림값·가산폭은 건너뛴다."""
    previous = 0
    for match in RATE.finditer(text):
        head, tail = text[:match.start()], text[match.end():]
        before, previous = text[previous:match.start()], match.end()
        if (RANGE_BEFORE.search(head) or RANGE_AFTER.match(tail)
                or VAGUE_AFTER.match(tail) or EXTRA_BEFORE.search(head)):
            continue
        rate = Decimal(match.group(1))
        if Decimal("0") < rate <= Decimal("30"):
            yield before, rate


def _header(cells: list[str]) -> list[str]:
    """표 머리글의 열마다 금리 종류. 금리 열이 아니면 빈 문자열."""
    labels = []
    for cell in cells:
        if _other_period(cell) or re.search(r"우대|가산|세후|해지", cell.replace("최고우대", "최고").replace("최고 우대", "최고")):
            labels.append("")
        else:
            labels.append(_label_in(cell) or ("금리" if "금리" in cell else ""))
    return labels


def _claims_in_text(answer: str, claim: Claim):
    """답변에서 이 상품의 (금리, 종류)를 모두 찾는다.

    문장은 상품 이름 뒤부터 다음 상품이나 은행 이름 전까지만 그 상품의 것으로 본다.
    표는 머리글과 같은 열의 숫자를 짝짓는다. 불명확한 구간은 버린다.
    """
    loan = claim.kind == "loan"
    columns: list[str] = []
    for raw in answer.splitlines():
        line = unicodedata.normalize("NFC", raw)
        table = "|" in line
        cells = line.strip().strip("|").split("|") if table else []
        if not table:
            columns = []
        elif not RATE.search(line) and ("금리" in line or any(_header(cells))):
            columns = _header(cells)
            continue
        mentions = _mentions(line, loan)
        if not any(slug == claim.slug for _, _, slug in mentions):
            continue
        if loan and "전세" not in line and not (table and columns):
            continue

        if table and columns:
            # 한 행에 상품이 둘이면 어느 금리인지 알 수 없다.
            if {slug for _, _, slug in mentions} != {claim.slug}:
                continue
            if _other_period(line) or re.search(r"아님|아니라|아닌|종료", line):
                continue
            for cell, column in zip(cells, columns):
                if not column:
                    continue
                for before, rate in _rates(cell):
                    label = _label_in(before) or column
                    if not loan or label in ("평균금리", "최저금리"):
                        yield rate, label
            continue

        for start, end, slug in mentions:
            if slug != claim.slug:
                continue
            stops = [m[0] for m in mentions if m[0] >= end]
            stops += [m.start() for m in BANK_NAME.finditer(line) if m.start() >= end]
            segment = line[end:min(stops, default=len(line))]
            lead = line[:start].rsplit("%", 1)[-1]
            context = lead + " " + segment
            if _other_period(context) or re.search(r"아님|아니라|아닌|종료", context):
                continue
            for index, (before, rate) in enumerate(_rates(segment)):
                label = _label_in(before)
                if loan and not label and index == 0:
                    # 나열 문장은 줄 앞에 한 번 쓴 라벨을 따른다. 서로 다르면 버린다.
                    earlier = {name for word, name in LABELS if word in line[:start]}
                    label = earlier.pop() if len(earlier) == 1 else ""
                label = label or "금리"
                if loan:
                    if label in ("평균금리", "최저금리"):
                        yield rate, label
                elif label not in ("평균금리", "최저금리"):
                    yield rate, label


def _answer_claim(candidates: set[tuple[Decimal, str]], loan: bool) -> tuple[Decimal, str] | None:
    """한 답변의 주장 하나. 예적금은 최고금리, 대출은 평균금리를 먼저 본다."""
    for preferred in (("평균금리", "최저금리") if loan else ("최고금리",)):
        rates = {rate for rate, label in candidates if label == preferred}
        if rates:
            return (rates.pop(), preferred) if len(rates) == 1 else None
    if len({rate for rate, _ in candidates}) != 1:
        return None
    return max(candidates, key=lambda c: c[1] != "금리")


def _pick(candidates: dict[tuple[Decimal, str], set[str]], loan: bool):
    """숫자가 같고 라벨만 빠진 주장은 합치고, 가장 많은 모델이 말한 값을 고른다."""
    merged = {key: set(models) for key, models in candidates.items()}
    for rate, label in list(merged):
        if label != "금리":
            continue
        specific = [key for key in merged if key[0] == rate and key[1] != "금리"]
        if len(specific) == 1:
            merged[specific[0]] |= merged.pop((rate, label))
    order = ("평균금리", "최저금리") if loan else ("최고금리", "기본금리", "금리")
    # 동률이면 예적금은 높은 금리, 대출은 낮은 금리를 쓴다.
    return max(merged.items(), key=lambda item: (
        len(item[1]), -item[0][0] if loan else item[0][0], -order.index(item[0][1])))


def _with_records(confirmed: list[Claim]) -> tuple[Claim, ...]:
    """이번 주에 확인한 상품을 앞에 두고, 나머지는 이전 기록으로 채운다."""
    keys = {(c.kind, c.slug) for c in confirmed}
    return tuple(confirmed) + tuple(c for c in CLAIMS if (c.kind, c.slug) not in keys)


def _answers(payload: dict) -> tuple[str, list[tuple[str, str, str]]]:
    """응답의 측정 주와 (질문, 모델명, 답변)."""
    results = payload.get("results")
    if not isinstance(results, list):
        raise Unavailable("응답 형식")
    weeks = set()
    seen = set()
    answers = []
    for result in results:
        slug = result["question"]["slug"]
        if slug not in (SAVING, LOAN) or slug in seen:
            continue
        seen.add(slug)
        week = date.fromisoformat(result["week_start"]).isoformat()
        weeks.add(week)
        models = {str(m["model_id"]): m["name"] for m in result["models"]}
        for response in result["responses"]:
            if response.get("status") != "ok" or response.get("week_start") != week:
                continue
            model = models.get(str(response.get("model_id")))
            answer = response.get("response_text")
            if not isinstance(model, str) or not model or not isinstance(answer, str):
                continue
            answers.append((slug, model, answer))
    if seen != {SAVING, LOAN} or len(weeks) != 1:
        raise Unavailable("측정 주 불일치")
    return weeks.pop(), answers


def extract(payload: dict) -> Catalog:
    """하나 이상의 모델이 동일하게 주장한 값은 모델명을 함께 표시한다."""
    week, answers = _answers(payload)
    found = {}
    for slug, model, answer in answers:
        for claim in CLAIMS:
            loan = claim.kind == "loan"
            if loan != (slug == LOAN):
                continue
            value = _answer_claim(set(_claims_in_text(answer, claim)), loan)
            if value:
                found.setdefault(claim.slug, {}).setdefault(value, set()).add(model)
    claims = []
    for item in CLAIMS:
        if item.slug not in found:
            continue
        (rate, label), models = _pick(found[item.slug], item.kind == "loan")
        claims.append(replace(item, rate=rate, rate_label=label, models=tuple(sorted(models)),
                              week=week, origin="api"))
    if not claims:
        raise Unavailable("확인 가능한 주장 없음")
    return Catalog(_with_records(claims), week, "api", answers=tuple(answers))


def fetch(key: str) -> Catalog:
    try:
        response = httpx.get(API, headers={"Authorization": f"Bearer {key}"},
                             params={"slugs": f"{SAVING},{LOAN}", "language": "ko"},
                             timeout=8)
        if response.status_code != 200:
            raise Unavailable(f"http_{response.status_code}")
        result = extract(response.json())
        return replace(result, stale=bool(response.headers.get("X-GenRank-Stale")))
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, ImportError) as exc:
        raise Unavailable(type(exc).__name__) from None


def _path() -> Path:
    configured = os.getenv("GENRANK_SNAPSHOT_PATH")
    if configured:
        return Path(configured)
    if os.getenv("VERCEL"):
        return Path(tempfile.gettempdir()) / "nae-ija" / "genrank-claims.json"
    return Path(__file__).resolve().parents[1] / "data" / "genrank-claims.json"


def _expected_week() -> str:
    """일요일 KST에는 지난 주 캐시를 사용하고 월요일부터 새로운 주를 확인한다."""
    today = datetime.now(timezone(timedelta(hours=9))).date()
    sunday = today - timedelta(days=(today.weekday() + 1) % 7)
    return (sunday - timedelta(days=7) if today.weekday() == 6 else sunday).isoformat()


def _with_extras(catalog: Catalog, extras: tuple[Claim, ...], incomplete: bool) -> Catalog:
    """이번 주에 찾은 새 상품을 확인한 상품 뒤에 둔다."""
    base = [c for c in catalog.claims if (c.kind, c.slug) in BY_KEY]
    claims = ([c for c in base if c.origin == "api"] + list(extras) + [c for c in base if c.origin != "api"])
    return replace(catalog, claims=tuple(claims), incomplete=incomplete)


def _extras(catalog: Catalog | None, week: str) -> tuple[Claim, ...]:
    """이 주에 찾아 둔 새 상품."""
    if catalog is None or catalog.week != week:
        return ()
    return tuple(c for c in catalog.claims if (c.kind, c.slug) not in BY_KEY)


def save(catalog: Catalog, path: Path):
    from web import discover

    confirmed = [c for c in catalog.claims if c.origin == "api"]
    data = {"week": catalog.week, "stale": catalog.stale, "claims": [
        {"kind": c.kind, "slug": c.slug, "rate": str(c.rate), "rate_label": c.rate_label,
         "models": list(c.models)} for c in confirmed if (c.kind, c.slug) in BY_KEY
    ]}
    extras = [discover.to_row(c) for c in confirmed if (c.kind, c.slug) not in BY_KEY]
    if extras:
        data["extras"] = extras
    if catalog.incomplete:
        data["incomplete"] = True
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        json.dump(data, tmp, ensure_ascii=False)
        name = tmp.name
    try:
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def load(path: Path) -> Catalog | None:
    from web import discover

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        week = date.fromisoformat(data["week"]).isoformat()
        claims = []
        for row in data["claims"]:
            base = BY_KEY[(row["kind"], row["slug"])]
            rate = Decimal(row["rate"])
            if not rate.is_finite() or not 0 < rate <= 30 or row["rate_label"] not in ("금리", *(v for _, v in LABELS)):
                return None
            if not row["models"] or not all(isinstance(m, str) for m in row["models"]):
                return None
            claims.append(replace(base, rate=rate, rate_label=row["rate_label"], models=tuple(row["models"]),
                                  week=week, origin="api"))
        extras = tuple(discover.from_row(row, week, "api") for row in data.get("extras", []))
        if claims:
            catalog = Catalog(_with_records(claims), week, "api", bool(data.get("stale")))
            return _with_extras(catalog, extras, bool(data.get("incomplete")))
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, AttributeError):
        pass
    return None


def _keep(path: Path):
    try:
        save(_cached, path)
    except OSError:
        pass  # 읽기 전용 배포에서도 메모리 캐시는 계속 사용한다.


def _start(answers: tuple[tuple[str, str, str], ...], week: str) -> Future:
    """새 상품 찾기를 뒤에서 시작한다. 화면이 기다리지 않아도 끝까지 진행한다."""
    from web import discover

    future: Future = Future()

    def run():
        try:
            future.set_result(discover.find(answers, week))
        except Exception as exc:
            # 답변 원문이나 요청 주소가 남지 않도록 오류 종류만 넘긴다.
            future.set_result(((), False))
            _logger.warning("product discovery failed: %s", type(exc).__name__)

    threading.Thread(target=run, daemon=True).start()
    return future


def _collect():
    """끝난 상품 찾기 결과를 캐시에 반영한다. _lock 안에서 부른다."""
    global _cached, _next_check, _job
    if _job is None or not _job[1].done():
        return
    week, future = _job
    _job = None
    if _cached is None or _cached.week != week:
        return
    extras, complete = future.result()
    if not complete:
        # 일부만 찾았으면 앞서 찾은 상품도 두고, 곧 다시 찾는다.
        keys = {(c.kind, c.slug) for c in extras}
        extras += tuple(c for c in _extras(_cached, week) if (c.kind, c.slug) not in keys)
    _cached = _with_extras(_cached, extras, not complete)
    _next_check = time.monotonic() + (CHECK_SECONDS if complete else RETRY_SECONDS)
    _keep(_path())


def wait_for_products(seconds: float):
    """진행 중인 상품 찾기를 기다린다. 수집 명령에서 쓴다."""
    job = _job
    if job is not None:
        wait([job[1]], timeout=seconds)


def get_catalog() -> Catalog:
    """같은 측정 주에는 캐시를 사용하고 새 주에 갱신한다."""
    from web import discover

    with _lock:
        started = time.monotonic()
        _collect()
        return discover.with_file(_refresh(started))


def _refresh(started: float) -> Catalog:
    global _cached, _next_check, _last_error, _job
    from web import discover

    now = time.monotonic()
    if _cached is not None and now < _next_check:
        return _cached
    path = _path()
    previous = (_cached if _cached and _cached.origin == "api" else None) or load(path)
    key = os.getenv("GENRANK_API_KEY", "").strip().strip("\"'")
    # 새 상품을 다 찾지 못한 이번 주 기록은 잠시 뒤 다시 확인한다.
    current = previous is not None and not previous.stale and previous.week >= _expected_week()
    # The API measures weekly. Reuse the same week's snapshot, including
    # in a newly started worker, rather than spending quota on every visit.
    if current and key and not previous.incomplete:
        _cached, _next_check = previous, now + CHECK_SECONDS
        _last_error = None
        return _cached
    # If a new measurement has not arrived yet, throttle cold-start
    # requests too. A later request will retry after six hours.
    if _cached is None and previous and key:
        try:
            age = time.time() - path.stat().st_mtime
            limit = RETRY_SECONDS if previous.incomplete else CHECK_SECONDS
            if 0 <= age < limit:
                _cached = previous if current else replace(previous, stale=True)
                _next_check = now + (limit - age)
                return _cached
        except OSError:
            pass
    if key:
        try:
            received = fetch(key)
            answers = received.answers
            week = received.week
            _cached = replace(received, stale=received.stale or week < _expected_week(), answers=())
            _last_error = None
            _next_check = now + CHECK_SECONDS
            searching = False
            if week > discover.file_week():
                found = _extras(previous, week)
                if found and not previous.incomplete:
                    _cached = _with_extras(_cached, found, False)
                elif answers:
                    _cached = _with_extras(_cached, found, True)
                    _next_check = now + RETRY_SECONDS
                    searching = True
            _keep(path)
            if searching:
                if _job is None or _job[0] != week:
                    _job = (week, _start(answers, week))
                wait([_job[1]], timeout=max(0, started + SCREEN_SECONDS - time.monotonic()))
                _collect()
            return _cached
        except Unavailable as exc:
            # The user-facing status and runtime log contain only a fixed
            # reason/type or HTTP status, never response text or the key.
            _last_error = str(exc)
            _logger.warning("GenRank refresh failed: %s", _last_error)
    else:
        _last_error = "key_missing"
    # 이번 주 기록은 새 상품을 다시 찾지 못해도 갱신 전 기록이 아니다.
    _cached = (previous if current and key else replace(previous, stale=True)) if previous else MANUAL
    _next_check = now + RETRY_SECONDS
    return _cached


def diagnostic() -> dict:
    """Safe status of the cached API attempt. Does not bypass the refresh TTL."""
    catalog = get_catalog()
    return {
        "ok": catalog.origin == "api",
        "origin": catalog.origin,
        "week": catalog.week,
        "claims": sum(c.origin == catalog.origin for c in catalog.claims),
        "stale": catalog.stale,
        "reason": _last_error,
    }
