"""최근 9주 동안 AI가 은행별 전세대출 금리를 말한 답.

답변마다 말한 AI와 금리 종류가 달라, 대표값을 이어 "금리가 바뀌었다"고 하지 않고 답을 하나씩 센다.
파일은 pipeline.catalog가 만들며 AI가 말한 금리, 종류, 모델명, 측정 주와 주별 답변 수만 담는다.
"""

import json
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from web import genrank, jeonse
from web.claims import Claim
from web.interest import loan_interest

FILE = Path(__file__).with_name("loan_history.json")
WEEKS = 9
LABELS = ("평균금리", "최저금리")
# GenRank에 등록된 질문 문장. 월세를 묻지 않은 질문이라는 점을 화면에 함께 밝힌다.
QUESTION = "전세자금대출 금리 낮은 은행 어디야?"


@dataclass(frozen=True)
class Said:
    week: str
    company: str
    model: str
    rate: Decimal
    label: str


@dataclass(frozen=True)
class Asked:
    said: Said
    interest: int
    pick: str


@dataclass(frozen=True)
class Counted:
    """한 주의 답변 수. rated는 금리를 숫자로 말한 답, rent는 월세를 말한 답이다."""
    week: str
    total: int
    rated: int
    rent: int


@dataclass(frozen=True)
class Silence:
    """AI 답에 월세가 나온 적이 있는지 센 결과."""
    weeks: tuple[Counted, ...]

    @property
    def total(self) -> int:
        return sum(w.total for w in self.weeks)

    @property
    def rated(self) -> int:
        return sum(w.rated for w in self.weeks)

    @property
    def rent(self) -> int:
        return sum(w.rent for w in self.weeks)


def first_week(week: str) -> str:
    return (date.fromisoformat(week) - timedelta(weeks=WEEKS - 1)).isoformat()


def next_check(week: str) -> date:
    """다음 측정 주를 확인하기 시작하는 월요일."""
    return date.fromisoformat(week) + timedelta(days=8)


def to_row(said: Said) -> dict:
    return {"week": said.week, "company": said.company, "model": said.model,
            "rate": str(said.rate), "label": said.label}


def from_row(row: dict) -> Said:
    rate = Decimal(row["rate"])
    if (not rate.is_finite() or not 0 < rate <= 30 or row["label"] not in LABELS
            or not all(isinstance(row[k], str) and row[k] for k in ("company", "model"))):
        raise ValueError("history row")
    return Said(date.fromisoformat(row["week"]).isoformat(), row["company"], row["model"], rate, row["label"])


def read_file(path: Path | None = None) -> tuple[Said, ...]:
    """저장해 둔 답. 없거나 읽을 수 없으면 비어 있다."""
    try:
        data = json.loads((path or FILE).read_text(encoding="utf-8"))
        return tuple(from_row(row) for row in data["answers"])
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, AttributeError):
        return ()


def silence(week: str, path: Path | None = None) -> Silence | None:
    """week까지 최근 9주의 답변 수. 집계가 없으면 None."""
    try:
        rows = json.loads((path or FILE).read_text(encoding="utf-8"))["counts"]
        found = [Counted(date.fromisoformat(r["week"]).isoformat(), *(r[k] for k in ("total", "rated", "rent"))) for r in rows]
        if any(type(n) is not int or not 0 <= n <= c.total for c in found for n in (c.total, c.rated, c.rent)):
            return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    found = sorted((c for c in found if first_week(week) <= c.week <= week and c.total), key=lambda c: c.week, reverse=True)
    return Silence(tuple(found)) if found else None


def answers(claim: Claim, catalog: genrank.Catalog) -> tuple[Said, ...]:
    """이 은행의 금리를 말한 답을 최근 주부터. 파일에 없는 주는 지금 보여 주는 금리로 채운다."""
    if claim.kind != "loan":
        return ()
    first = first_week(catalog.week)
    found = [s for s in read_file() if s.company == claim.company and first <= s.week <= catalog.week]
    if claim.origin == "api" and claim.rate_label in LABELS and not any(s.week == claim.week for s in found):
        found += [Said(claim.week, claim.company, model, claim.rate, claim.rate_label) for model in claim.models]
    return tuple(sorted(found, key=lambda s: (-date.fromisoformat(s.week).toordinal(), s.model)))


def asked(claim: Claim, catalog: genrank.Catalog, loan: int, rent: int) -> tuple[Asked, ...]:
    """답마다 매달 이자를 계산해 월세와 비교한다. 답이 하나뿐이면 비교할 것이 없어 비운다."""
    found = answers(claim, catalog)
    if len(found) < 2:
        return ()
    rows = []
    for said in found:
        interest = loan_interest(loan, said.rate, 1)
        rows.append(Asked(said, interest, jeonse.pick(interest, rent)))
    return tuple(rows)


@dataclass(frozen=True)
class Tally:
    """답을 하나씩 센 결과. 답이 몇 개뿐이라 확률이나 비율로 바꾸지 않는다."""
    total: int
    jeonse: int
    wolse: int
    same: int

    @property
    def split(self) -> int:
        """적은 쪽의 수. 클수록 고르게 갈린다."""
        return min(self.jeonse, self.wolse)


def tally(rows: tuple[Asked, ...]) -> Tally:
    picks = [row.pick for row in rows]
    return Tally(len(rows), picks.count(jeonse.JEONSE), picks.count(jeonse.WOLSE), picks.count(jeonse.SAME))


@dataclass(frozen=True)
class Checked:
    """AI가 말한 은행 금리 하나와, 그 은행의 공시 평균금리로 계산한 매달 이자."""
    said: Said
    interest: int
    official: int


def checked(catalog: genrank.Catalog, averages: dict[str, Decimal], loan: int) -> tuple[Checked, ...]:
    """최근 9주 답변에 나온 은행 금리 전체. 공시 평균금리가 없는 은행은 뺀다."""
    first = first_week(catalog.week)
    return tuple(Checked(said, loan_interest(loan, said.rate, 1), loan_interest(loan, averages[said.company], 1))
                 for said in read_file() if first <= said.week <= catalog.week and said.company in averages)


def agrees(interest: int, official: int, rent: int) -> bool:
    """두 이자를 월세와 비교한 결과가 같은 쪽인가. 공시 이자가 월세와 같으면 어느 쪽도 아니다."""
    side = jeonse.pick(official, rent)
    return side != jeonse.SAME and jeonse.pick(interest, rent) == side


def hits(rows: tuple[Checked, ...], rent: int) -> dict[str, tuple[int, int]]:
    """금리 종류마다 (공시로 계산한 결과와 같은 수, 전체 수)."""
    found = {}
    for label in reversed(LABELS):
        same = [agrees(row.interest, row.official, rent) for row in rows if row.said.label == label]
        if same:
            found[label] = (sum(same), len(same))
    return found


def spread(rows: tuple[Asked, ...]) -> str:
    """답에 나온 금리의 폭. 월세와 관계없다."""
    rates = [row.said.rate for row in rows]
    if not rows or min(rates) == max(rates):
        return ""
    labels = {row.said.label for row in rows}
    kind = f"모두 {next(iter(labels))}를 말했지만" if len(labels) == 1 else "최저금리와 평균금리가 섞여 있고,"
    return f"{kind} 금리가 {min(rates):.2f}%부터 {max(rates):.2f}%까지 다릅니다."


def reason(rows: tuple[Asked, ...]) -> str:
    """답이 갈린 이유 중 답변에서 확인되는 것만 쓴다. rent.js의 reason()과 같은 문장이다."""
    sides = {side: {row.said.label for row in rows if row.pick == side} for side in (jeonse.JEONSE, jeonse.WOLSE)}
    if all(row.pick != jeonse.SAME for row in rows) and all(len(labels) == 1 for labels in sides.values()):
        (first,), (second,) = sides.values()
        if first != second:
            return f"전세가 나온 답변은 모두 {first}, 월세가 나온 답변은 모두 {second}를 말했습니다."
    return spread(rows)
