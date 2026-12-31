"""이번 주 AI 답변에 나온 상품 목록(web/catalog.json)과 전세대출 답 기록(web/loan_history.json)을 갱신한다.

실행: uv run --env-file .env python -m pipeline.catalog
이번 주 상품은 새로 쓰고, 이번 주에 없는 이전 상품은 원래 측정 주 그대로 남긴다.
답변 원문과 공시 금리·우대조건·한도는 저장하지 않는다.
"""

import json
import os
from pathlib import Path

from pipeline import history
from web import discover, fss, genrank
from web import history as records
from web.claims import Claim


def merge(old: tuple[Claim, ...], new: tuple[Claim, ...], week: str) -> list[dict]:
    keys = {(c.kind, c.slug) for c in new}
    # 같은 주를 다시 실행하면 이번에 찾지 못한 이번 주 항목은 남기지 않는다.
    kept = [c for c in old if c.week < week and (c.kind, c.slug) not in keys]
    return [discover.to_row(c) | {"week": c.week}
            for c in sorted([*new, *kept], key=lambda c: (c.kind, c.slug))]


def write(rows: list[dict], path: Path):
    lines = ",\n".join("  " + json.dumps(row, ensure_ascii=False) for row in rows)
    path.write_text(f'{{"claims": [\n{lines}\n]}}\n', encoding="utf-8", newline="\n")


def main() -> int:
    key = os.getenv("GENRANK_API_KEY", "").strip().strip("\"'")
    try:
        received = genrank.fetch(key)
    except genrank.Unavailable as exc:
        print(f"AI 답변을 가져오지 못했습니다({exc}). 기존 목록은 유지됩니다.")
        return 1
    if received.stale or received.week < discover.file_week():
        print("최신 AI 측정 주를 확인하지 못했습니다. 기존 목록은 유지됩니다.")
        return 1
    listing = fss.lookup_all(True)
    if not listing.products or listing.failed:
        print("공시를 모두 조회하지 못했습니다. 기존 목록은 유지됩니다.")
        return 1
    found = discover.claims(received.answers, listing, received.week)
    try:
        past = {week: history.fetch(key, week) for week in history.weeks(received.week)}
    except genrank.Unavailable as exc:
        print(f"지난 답변을 가져오지 못했습니다({exc}). 기존 목록은 유지됩니다.")
        return 1
    said = [row for week, answers in past.items() for row in history.read(answers, listing, week)]
    counts = [history.count(answers, week) for week, answers in past.items()]
    rows = merge(discover.read_file(), found, received.week)
    write(rows, discover.FILE)
    history.write(said, records.FILE, counts)
    print(f"{received.week} 주 · 추가 상품 {len(found)}개, 이전 기록 {len(rows) - len(found)}개, 전세대출 답 {len(said)}개, "
          f"답변 {sum(c.total for c in counts)}개 중 월세를 말한 답 {sum(c.rent for c in counts)}개")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
