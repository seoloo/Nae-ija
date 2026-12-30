"""전세대출 이자와 월세를 매달 내는 돈으로 비교한다.

같은 월세라도 AI가 말한 금리로 계산할 때와 공시 평균금리로 계산할 때 덜 드는 쪽이 달라질 수 있다.
그 구간이 "답이 뒤집히는 구간"이다. 보증료, 세금, 이사비는 넣지 않는다.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from web import genrank, week
from web.interest import loan_interest

TERM = 24  # 주택임대차 계약 2년
STEP = 10_000  # 월세를 움직이는 단위
JEONSE, WOLSE, SAME = "jeonse", "wolse", "same"
NAMES = {JEONSE: "전세", WOLSE: "월세"}


def pick(interest: int, rent: int) -> str:
    """매달 내는 돈이 적은 쪽."""
    if interest == rent:
        return SAME
    return JEONSE if interest < rent else WOLSE


@dataclass(frozen=True)
class Choice:
    loan: int
    rent: int
    ai: int  # AI가 말한 금리로 매달 내는 이자
    ai_pick: str
    even: Decimal  # 매달 이자가 월세와 같아지는 금리
    fss: int | None = None  # 공시 평균금리(상품별 평균 중 가장 낮은 값)로 매달 내는 이자
    fss_pick: str = ""
    fss_term: int | None = None  # 공시 평균금리로 2년 동안 내는 이자
    term_gap: int = 0  # 2년 동안 AI 금리보다 더 내는 이자. 음수면 덜 낸다.

    @property
    def flipped(self) -> bool:
        return {self.ai_pick, self.fss_pick} == {JEONSE, WOLSE}

    @property
    def rent_gap(self) -> int | None:
        """공시 평균금리가 그대로일 때 2년 동안 전세가 월세보다 더 드는 돈. 음수면 덜 든다."""
        return None if self.fss_term is None else self.fss_term - self.rent * TERM

    @property
    def band(self) -> tuple[int, int] | None:
        """월세가 두 값 사이에 있으면 답이 뒤집힌다. 두 금리가 같으면 구간이 없다."""
        if self.fss is None or self.fss == self.ai:
            return None
        return min(self.ai, self.fss), max(self.ai, self.fss)


def choose(rate: Decimal, average: Decimal | None, loan: int, rent: int) -> Choice:
    ai = loan_interest(loan, rate, 1)
    even = (Decimal(rent) * 1200 / loan).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if average is None:
        return Choice(loan, rent, ai, pick(ai, rent), even)
    fss = loan_interest(loan, average, 1)
    term = loan_interest(loan, average, TERM)
    return Choice(loan, rent, ai, pick(ai, rent), even, fss, pick(fss, rent), term,
                  term - loan_interest(loan, rate, TERM))


def by_month(rate: Decimal, loan: int) -> list[int]:
    """계약한 날부터 2년까지, 그 달까지 낸 이자의 합."""
    return [loan_interest(loan, rate, month) for month in range(TERM + 1)]


def example_rent(rate: Decimal, average: Decimal | None, loan: int) -> int:
    """월세를 아직 넣지 않았을 때 보여 줄 예시. 두 이자의 가운데를 보기 좋은 단위로 맞춘다."""
    ai = loan_interest(loan, rate, 1)
    fss = ai if average is None else loan_interest(loan, average, 1)
    middle = Decimal(ai + fss) / 2
    for unit in (50_000, STEP):
        rent = int((middle / unit).quantize(Decimal(1), rounding=ROUND_HALF_UP)) * unit
        if rent and (ai == fss or min(ai, fss) < rent < max(ai, fss)):
            return rent
    return max(1, int(middle))


def axis(values: list[int], rent: int) -> tuple[int, int]:
    """이자와 월세가 모두 들어가는 눈금의 양 끝."""
    low, high = min(values + [rent]), max(values + [rent])
    pad = max(5 * STEP, (high - low) // 4)
    return max(STEP, (low - pad) // STEP * STEP), -(-(high + pad) // STEP) * STEP


@dataclass(frozen=True)
class Bank:
    row: week.Row
    choice: Choice

    @property
    def below_floor(self) -> bool:
        """AI가 말한 최저금리가 공시 최저금리보다 낮은가. 같은 종류끼리만 비교한다."""
        claim, found = self.row.claim, self.row.found
        return bool(found and found.floor is not None and claim.rate_label == "최저금리" and claim.rate < found.floor)


def banks(items: list[week.Row], loan: int, rent: int) -> list[Bank]:
    """공시와 비교한 은행. AI 금리로 낸 이자가 적은 순서가 아니라 답이 뒤집히는 구간이 넓은 순서다."""
    found = [Bank(row, choose(row.claim.rate, row.found.low, loan, rent)) for row in items if row.found]
    return sorted(found, key=lambda bank: (-abs(bank.choice.term_gap), bank.row.claim.title))


def short_headline(catalog: genrank.Catalog, compared: list[Bank]) -> str | None:
    """첫 화면 제목 아래에 놓는 한 줄."""
    lowest = [bank for bank in compared if bank.row.claim.rate_label == "최저금리" and bank.row.found.floor is not None]
    below = sum(bank.below_floor for bank in lowest)
    if below:
        return f"{week.period(catalog)} AI 최저금리 {len(lowest)}개 중 {below}개, 공시 최저보다 낮음"
    flipped = sum(bank.choice.flipped for bank in compared)
    return f"{week.period(catalog)} 은행 {len(compared)}곳 중 {flipped}곳에서 답이 뒤집힘" if flipped else None


def headline(catalog: genrank.Catalog, compared: list[Bank]) -> str | None:
    """공시 최저금리보다 낮은 AI 최저금리의 수. 비교할 최저금리가 없으면 문장을 만들지 않는다."""
    lowest = [bank for bank in compared if bank.row.claim.rate_label == "최저금리" and bank.row.found.floor is not None]
    if not lowest:
        return None
    name = week.period(catalog)
    subject = "이번 주 AI가 말한" if name == "이번 주" else f"{name}에서 AI가 말한"
    below = sum(bank.below_floor for bank in lowest)
    if not below:
        return f"{subject} 전세대출 최저금리 {len(lowest)}개는 모두 공시 최저금리 이상입니다."
    return f"{subject} 전세대출 최저금리 {len(lowest)}개 중 {below}개는 은행이 공시한 최저금리보다 낮습니다."
