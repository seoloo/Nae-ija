"""이번 주 AI가 말한 금리를 공시와 한 번에 견준다.

공시 값은 저장할 수 없으므로 결과는 그 요청 안에서만 쓰고 어디에도 남기지 않는다.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from web import fss, genrank
from web.claims import Claim
from web.compare import Comparison, compare
from web.fss import Disclosure

MAX_LOOKUPS = 12  # 동시에 조회하는 수
FAILED = "공시를 불러오지 못해 견주지 못했습니다"
MISSING = "공시에서 확인 안 됨"


@dataclass(frozen=True)
class Row:
    claim: Claim
    found: Disclosure | None = None
    r: Comparison | None = None
    reason: str = ""  # 견주지 못한 이유

    @property
    def without_conditions(self) -> bool:
        """AI가 말한 금리를 우대조건 없이(공시 기본금리로) 받을 수 있는가."""
        return self.found is not None and self.claim.rate <= self.found.low


def _row(claim: Claim, amount: int) -> Row:
    try:
        found = fss.lookup(claim)
    except fss.Unavailable:
        return Row(claim, reason=FAILED)
    if found is None:
        return Row(claim, reason=MISSING)
    return Row(claim, found, compare(claim, amount, found))


def rows(catalog: genrank.Catalog, amounts: dict[str, int], loan: bool = True) -> list[Row]:
    """카탈로그 순서 그대로 동시에 조회한다.

    API 카탈로그에 채워 둔 이전 기록은 이번 주에 말한 금리가 아니므로 뺀다.
    """
    claims = [c for c in catalog.claims if c.origin == catalog.origin and (loan or c.kind != "loan")]
    if not claims:
        return []
    # 같은 은행·종류는 한 번만 조회한다.
    banks: dict[tuple, list[Claim]] = {}
    for claim in claims:
        banks.setdefault((claim.kind, claim.group, claim.company), []).append(claim)

    def look(group: list[Claim]) -> list[Row]:
        with fss.shared():
            return [_row(c, amounts[c.kind]) for c in group]

    with ThreadPoolExecutor(max_workers=min(MAX_LOOKUPS, len(banks))) as pool:
        done = {(row.claim.kind, row.claim.slug): row for group in pool.map(look, banks.values()) for row in group}
    return [done[c.kind, c.slug] for c in claims]


def period(catalog: genrank.Catalog) -> str:
    """이번 주 기록이 아니거나 갱신을 확인하지 못했으면 측정 주를 밝힌다."""
    if catalog.stale:
        return f"{catalog.week} 주 갱신 전 기록"
    if catalog.origin == "manual":
        return f"{catalog.week} 주 기록"
    return "이번 주"


def headline(catalog: genrank.Catalog, items: list[Row]) -> str | None:
    """예적금 N개 중 M개. 견준 것이 하나도 없으면 문장을 만들지 않는다."""
    compared = [row for row in items if row.found and row.claim.kind != "loan"]
    if not compared:
        return None
    name = period(catalog)
    subject = "이번 주 AI가 말한" if name == "이번 주" else f"{name}에서 AI가 말한"
    count = sum(row.without_conditions for row in compared)
    return f"{subject} 예적금 금리 {len(compared)}개 중 우대조건 없이 받을 수 있는 금리는 {count}개입니다."
