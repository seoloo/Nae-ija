"""최근 9주의 전세대출 답변에서 은행별 AI 금리 기록(web/loan_history.json)을 만든다.

pipeline.catalog가 함께 실행한다. 답변 원문은 메모리에서만 읽고, 공시 금리는 저장하지 않는다.
"""

import json
import re
from datetime import date, timedelta
from pathlib import Path

import httpx

from web import genrank, paste
from web.claims import CLAIMS
from web.fss import Listing
from web.history import WEEKS, Counted, Said, to_row

API = f"https://www.genrank.com/api/v2/questions/{genrank.LOAN}/results"


def weeks(latest: str) -> list[str]:
    return [(date.fromisoformat(latest) - timedelta(weeks=n)).isoformat() for n in range(WEEKS)]


def fetch(key: str, week: str) -> list[tuple[str, str]]:
    """그 주의 (모델명, 답변 원문)."""
    try:
        response = httpx.get(API, headers={"Authorization": f"Bearer {key}"},
                             params={"language": "ko", "week": week}, timeout=20)
        if response.status_code != 200:
            raise genrank.Unavailable(f"http_{response.status_code}")
        payload = response.json()
        if payload["week_start"] != week:
            raise genrank.Unavailable("측정 주 불일치")
        models = {m["model_id"]: m["name"] for m in payload["models"]}
        return [(models[r["model_id"]], r["response_text"]) for r in payload["responses"]
                if r["status"] == "ok" and r["week_start"] == week and isinstance(r["response_text"], str)]
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise genrank.Unavailable(type(exc).__name__) from None


def read(answers: list[tuple[str, str]], listing: Listing, week: str) -> list[Said]:
    """답변 하나에서 은행마다 금리 하나. 서로 다른 값을 말해 정할 수 없으면 뺀다."""
    found = []
    for model, text in answers:
        said: dict[str, set] = {}
        for item in paste.extract(text, listing).items:
            if item.claim.kind == "loan":
                said.setdefault(item.claim.company, set()).add((item.claim.rate, item.claim.rate_label))
        for claim in CLAIMS:
            if claim.kind == "loan":
                values = set(genrank._claims_in_text(text, claim))
                if values:
                    said.setdefault(claim.company, set()).update(values)
        for company, values in sorted(said.items()):
            value = genrank._answer_claim(values, True)
            # "3%"처럼 소수점이 없는 값은 어림값일 수 있어 뺀다.
            if value and value[0] % 1:
                found.append(Said(week, company, model, *value))
    return found


# 참고 자료 목록과 링크 제목은 답변 본문이 아니고, "전월세보증금 대출"은 대출 상품 이름이다.
_NOT_BODY = re.compile(r"\n#+\s*(References|참고 자료|출처)\b.*|\n\[\d+\]\s[^\n]*|\[[^\]]*\]\([^)]*\)", re.S)
_LOAN_NAME = re.compile(r"전\s*(세\s*)?[·/,]?\s*월세\s*(보증금|자금|대출)")
_RATE = re.compile(r"\d\.\d+\s*%")


def body(text: str) -> str:
    return _LOAN_NAME.sub("", _NOT_BODY.sub("", text))


def count(answers: list[tuple[str, str]], week: str) -> Counted:
    """본문에 월세가 한 번이라도 나오면 비교하지 않았어도 월세를 말한 답으로 센다."""
    texts = [body(text) for _, text in answers]
    return Counted(week, len(texts), sum(bool(_RATE.search(t)) for t in texts), sum("월세" in t for t in texts))


def write(rows: list[Said], path: Path, counts: list[Counted] = ()):
    lines = ",\n".join("  " + json.dumps(to_row(row), ensure_ascii=False)
                       for row in sorted(rows, key=lambda s: (s.week, s.company, s.model)))
    weeks = ",\n".join("  " + json.dumps(vars(c)) for c in sorted(counts, key=lambda c: c.week))
    path.write_text(f'{{"answers": [\n{lines}\n],\n"counts": [\n{weeks}\n]}}\n', encoding="utf-8", newline="\n")
