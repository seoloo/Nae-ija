"""GenRank 최신 주 응답에서 확인 가능한 상품·금리 주장만 추출한다.

원문은 메모리에서만 처리하고 캐시는 구조화된 주장만 포함한다.
공시와 달리 AI 주장은 주 단위로 갱신되므로 매 화면에서 API를 호출하지 않는다.
"""
from dataclasses import dataclass, replace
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
RATE = re.compile(r"(?<![\d.])([0-9]{1,2}(?:\.[0-9]{1,4})?)\s*%(?!\s*[pP])")
RANGE = re.compile(r"\d(?:\.\d+)?\s*%?\s*[~～–—〜-]\s*\d")
LABELS = (("최고", "최고금리"), ("기본", "기본금리"), ("평균", "평균금리"), ("최저", "최저금리"))
ALIASES = {
    "busan-special": ("더특판정기예금", "더the특판정기예금"),
    "suhyup-first": ("sh첫만남우대예금", "첫만남우대예금"),
    "jeonbuk-123": ("jb123정기예금", "123정기예금"),
    "sc-egreen": ("e그린세이브예금",),
    "jeonbuk-direct": ("jb다이렉트예금통장", "jb다이렉트예금"),
    "gyeongnam-omyeon": ("오면우대하면우대정기적금", "오면우대하면우대적금"),
    "yegaram-pink": ("핑크스파이더스v6적금", "핑크스파이더스v6"),
    "welcome-likit": ("웰뱅라이킷적금",),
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

    def find(self, kind: str, slug: str) -> Claim | None:
        return next((c for c in self.claims if (c.kind, c.slug) == (kind, slug)), None)


class Unavailable(Exception):
    """인증키·원문·응답 내용은 오류에 넣지 않는다."""


MANUAL = Catalog(tuple(CLAIMS), WEEK, "manual")
_lock = threading.Lock()
_cached: Catalog | None = None
_next_check = 0.0
_last_error: str | None = None
_logger = logging.getLogger(__name__)


def _normalize(value: str) -> str:
    return re.sub(r"[^가-힣a-z0-9]", "", unicodedata.normalize("NFKC", value).lower())


def _claims_in_text(answer: str, claim: Claim):
    """상품 이름과 단일 금리가 같은 행에 있는 명확한 주장만 사용한다.

    여러 숫자/범위/다른 상품이 섞인 행, 우대금리 가산폭은 추정하지 않는다.
    표 헤더에 금리 종류가 명시된 단일 금리 열도 지원한다.
    """
    table_label = ""
    for line in answer.splitlines():
        normalized = _normalize(line)
        rates = list(RATE.finditer(line))
        labels = {label for word, label in LABELS if word in line}
        if "|" in line and not rates and "금리" in line and len(labels) == 1:
            table_label = next(iter(labels))
        elif "|" not in line and line.strip():
            table_label = ""
        if not any(a in normalized for a in ALIASES[claim.slug]):
            continue
        if claim.kind == "loan" and "전세" not in normalized and not table_label:
            continue
        # 문장에 둘 이상의 알려진 상품이 들어 있으면 귀속이 불명확하다.
        peers = [c for c in CLAIMS if c.kind == claim.kind and c.slug != claim.slug]
        if any(a in normalized for c in peers for a in ALIASES[c.slug]):
            continue
        if len(rates) != 1 or RANGE.search(line) or len(labels) > 1 or "%p" in line.lower():
            continue
        if re.search(r"(?:아님|아니라|아닌|종료|만기\s*\d+개월)", line):
            continue
        # 명시적인 12개월 이외 기간은 비교 대상에서 제외한다.
        months = re.findall(r"(\d+)\s*개월", line)
        if months and any(int(m) != 12 for m in months):
            continue
        label = next(iter(labels), table_label if "|" in line and table_label else "금리")
        if claim.kind == "loan" and label not in ("평균금리", "최저금리"):
            continue
        rate = Decimal(rates[0].group(1))
        if Decimal("0") < rate <= Decimal("30"):
            yield rate, label


def extract(payload: dict) -> Catalog:
    """하나 이상의 모델이 동일하게 주장한 값은 모델명을 함께 표시한다.

    다른 값이 여럿이면 가장 많은 모델이 말한 값을 채택한다. 동률인 상품은 제외한다.
    """
    results = payload.get("results")
    if not isinstance(results, list):
        raise Unavailable("응답 형식")
    weeks = set()
    seen = set()
    found = {}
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
            for claim in CLAIMS:
                if (claim.kind == "loan") != (slug == LOAN):
                    continue
                candidates = set(_claims_in_text(answer, claim))
                if len(candidates) == 1:
                    value = candidates.pop()
                    found.setdefault(claim.slug, {}).setdefault(value, set()).add(model)
    if seen != {SAVING, LOAN} or len(weeks) != 1:
        raise Unavailable("측정 주 불일치")
    claims = []
    for catalog_item in CLAIMS:
        candidates = found.get(catalog_item.slug, {})
        ranked = sorted(candidates.items(), key=lambda item: len(item[1]), reverse=True)
        if not ranked or (len(ranked) > 1 and len(ranked[0][1]) == len(ranked[1][1])):
            continue
        (rate, label), models = ranked[0]
        claims.append(replace(catalog_item, rate=rate, rate_label=label, models=tuple(sorted(models))))
    if not claims:
        raise Unavailable("확인 가능한 주장 없음")
    return Catalog(tuple(claims), weeks.pop(), "api")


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


def save(catalog: Catalog, path: Path):
    data = {"week": catalog.week, "stale": catalog.stale, "claims": [
        {"kind": c.kind, "slug": c.slug, "rate": str(c.rate), "rate_label": c.rate_label,
         "models": list(c.models)} for c in catalog.claims
    ]}
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        json.dump(data, tmp, ensure_ascii=False)
        name = tmp.name
    try:
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def load(path: Path) -> Catalog | None:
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
            claims.append(replace(base, rate=rate, rate_label=row["rate_label"], models=tuple(row["models"])))
        if claims:
            return Catalog(tuple(claims), week, "api", bool(data.get("stale")))
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, AttributeError):
        pass
    return None


def get_catalog() -> Catalog:
    """같은 측정 주에는 캐시를 사용하고 새 주에 갱신한다."""
    global _cached, _next_check, _last_error
    with _lock:
        now = time.monotonic()
        if _cached is not None and now < _next_check:
            return _cached
        path = _path()
        previous = (_cached if _cached and _cached.origin == "api" else None) or load(path)
        key = os.getenv("GENRANK_API_KEY", "").strip().strip("\"'")
        # The API measures weekly. Reuse the same week's snapshot, including
        # in a newly started worker, rather than spending quota on every visit.
        if previous and not previous.stale and key and previous.week >= _expected_week():
            _cached, _next_check = previous, now + 21600
            _last_error = None
            return _cached
        # If a new measurement has not arrived yet, throttle cold-start
        # requests too. A later request will retry after six hours.
        if _cached is None and previous and key:
            try:
                age = time.time() - path.stat().st_mtime
                if 0 <= age < 21600:
                    _cached, _next_check = replace(previous, stale=True), now + (21600 - age)
                    return _cached
            except OSError:
                pass
        if key:
            try:
                received = fetch(key)
                _cached = replace(received, stale=received.stale or received.week < _expected_week())
                _last_error = None
                try:
                    save(_cached, path)
                except OSError:
                    pass  # 읽기 전용 배포에서도 메모리 캐시는 계속 사용한다.
                _next_check = now + 21600
                return _cached
            except Unavailable as exc:
                # The user-facing status and runtime log contain only a fixed
                # reason/type or HTTP status, never response text or the key.
                _last_error = str(exc)
                _logger.warning("GenRank refresh failed: %s", _last_error)
        else:
            _last_error = "key_missing"
        _cached = replace(previous, stale=True) if previous else MANUAL
        _next_check = now + 900
        return _cached


def diagnostic() -> dict:
    """Safe status of the cached API attempt. Does not bypass the refresh TTL."""
    catalog = get_catalog()
    return {
        "ok": catalog.origin == "api",
        "origin": catalog.origin,
        "week": catalog.week,
        "claims": len(catalog.claims),
        "stale": catalog.stale,
        "reason": _last_error,
    }
