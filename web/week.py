"""이번 주 AI가 말한 금리를 공시와 한 번에 비교한다.

공시 값은 저장할 수 없으므로 결과는 그 요청 안에서만 쓰고 어디에도 남기지 않는다.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from web import fss, genrank
from web.claims import Claim
from web.compare import Comparison, compare
from web.fss import Disclosure

MAX_LOOKUPS = 12  # 동시에 조회하는 수
FAILED = "공시를 불러오지 못해 비교하지 못했습니다"
MISSING = "공시에서 확인 안 됨"


@dataclass(frozen=True)
class Row:
    claim: Claim
    found: Disclosure | None = None
    r: Comparison | None = None
    reason: str = ""  # 비교하지 못한 이유

    @property
    def without_conditions(self) -> bool:
        """AI가 말한 금리를 우대조건 없이(공시 기본금리로) 받을 수 있는가."""
        return self.found is not None and self.claim.rate <= self.found.low

    @property
    def above_disclosed(self) -> bool:
        """AI가 말한 예적금 금리가 공시 최고금리보다 높은가."""
        return self.found is not None and self.claim.kind != "loan" and self.claim.rate > self.found.high


def row(claim: Claim, amount: int) -> Row:
    try:
        found = fss.lookup(claim)
    except fss.Unavailable:
        return Row(claim, reason=FAILED)
    if found is None:
        return Row(claim, reason=MISSING)
    return Row(claim, found, compare(claim, amount, found))


def rows(catalog: genrank.Catalog, amounts: dict[str, int],
         kinds: tuple[str, ...] = ("deposit", "savings", "loan")) -> list[Row]:
    """카탈로그 순서 그대로 동시에 조회한다.

    API 카탈로그에 채워 둔 이전 기록은 이번 주에 말한 금리가 아니므로 뺀다.
    """
    claims = [c for c in catalog.claims if c.origin == catalog.origin and c.kind in kinds]
    if not claims:
        return []
    # 같은 은행·종류는 한 번만 조회한다.
    banks: dict[tuple, list[Claim]] = {}
    for claim in claims:
        banks.setdefault((claim.kind, claim.group, claim.company), []).append(claim)

    def look(group: list[Claim]) -> list[Row]:
        with fss.shared():
            return [row(c, amounts[c.kind]) for c in group]

    with ThreadPoolExecutor(max_workers=min(MAX_LOOKUPS, len(banks))) as pool:
        done = {(r.claim.kind, r.claim.slug): r for group in pool.map(look, banks.values()) for r in group}
    return [done[c.kind, c.slug] for c in claims]


def period(catalog: genrank.Catalog) -> str:
    """이번 주 기록이 아니거나 갱신을 확인하지 못했으면 측정 주를 밝힌다."""
    if catalog.stale:
        return f"{catalog.week} 주 갱신 전 기록"
    if catalog.origin == "manual":
        return f"{catalog.week} 주 기록"
    return "이번 주"


def _compared(items: list[Row]) -> list[Row]:
    return [row for row in items if row.found and row.claim.kind != "loan"]


def short_headline(catalog: genrank.Catalog, items: list[Row]) -> str | None:
    """첫 화면 제목 아래에 놓는 한 줄."""
    compared = _compared(items)
    count = sum(not row.without_conditions for row in compared)
    if not count:
        return None
    return f"{period(catalog)} AI 금리 {len(compared)}개 중 {count}개, 조건 없이는 못 받음"


def largest_gaps(items: list[Row], count: int = 3) -> list[Row]:
    """우대조건 없이 가입할 때 이자 차이가 큰 예적금. 차이가 없는 상품은 넣지 않는다."""
    short = [row for row in _compared(items) if row.r.gap_low > 0]
    return sorted(short, key=lambda row: -row.r.gap_low)[:count]


def headline(catalog: genrank.Catalog, items: list[Row]) -> str | None:
    """예적금 N개 중 조건 없이 받을 수 없는 M개. 비교한 것이 하나도 없으면 문장을 만들지 않는다."""
    compared = _compared(items)
    if not compared:
        return None
    name = period(catalog)
    subject = "이번 주 AI가 말한" if name == "이번 주" else f"{name}에서 AI가 말한"
    count = sum(not row.without_conditions for row in compared)
    if not count:
        return f"{subject} 예적금 금리 {len(compared)}개는 모두 우대조건 없이 받을 수 있습니다."
    sentence = f"{subject} 예적금 금리 {len(compared)}개 중 {count}개는 우대조건 없이 받을 수 없습니다."
    above = sum(row.above_disclosed for row in compared)
    return sentence + (f" 그중 {above}개는 공시 최고금리보다 높습니다." if above else "")
