"""붙여 넣은 AI 답변에서 금리를 찾아 공시 상품에 연결한다.

추측하지 않는다. 어느 상품의 금리인지 분명하지 않으면 연결하지 않는다.
붙여 넣은 글과 공시는 함수 안에서만 쓰고 저장하거나 로그에 남기지 않는다.
"""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

from web.claims import CLAIMS, Claim
from web.fss import Listing, Product
from web.genrank import ALIASES, RATE, _header, _label_in, _locate, _normalize, _other_period, _rates

MAX_RESULTS = 20
MAX_UNMATCHED = 5
LINE_WIDTH = 80
SPAN = 300  # 상품 이름 앞뒤로 살펴보는 최대 글자 수. 긴 줄에서 정규식이 느려지지 않게 한다.

NOT_FOUND = "어느 상품인지 확인하지 못함"
OTHER_TERM = "12개월 금리가 아니어서 비교하지 않음"
CONFLICT = "답변 안에서 금리가 서로 다름"

BANK_ALIASES = {
    "중소기업은행": ("기업은행", "IBK기업은행"),
    "한국산업은행": ("산업은행", "KDB산업은행"),
    "한국스탠다드차타드은행": ("SC제일은행", "제일은행"),
    "아이엠뱅크": ("iM뱅크", "대구은행"),
    "국민은행": ("KB국민은행",),
    "농협은행": ("NH농협은행",),
    "수협은행": ("Sh수협은행",),
}
# 상품명에 붙어 있어도 빼고 부를 수 있는 끝 괄호: 판매 채널과 이자 지급 방식
CHANNEL_WORD = (r"(?:영업점|창구|대면|비대면|모바일|인터넷|스마트폰|스마트|온라인|뱅킹|폰|앱|웹|"
                r"개인|만기\s*일시\s*지급식?|만기\s*지급식?|월\s*이자\s*지급식?|선\s*이자\s*지급식?|이자\s*지급식?|월\s*지급식?)")
CHANNEL = re.compile(
    rf"\s*[(\[（]\s*{CHANNEL_WORD}(?:[\s,/·+&.및]*{CHANNEL_WORD})*\s*(?:전용|가입|용)?\s*[)\]）]\s*$")
# 한글 옆 괄호 안이 영문자·한자뿐이면 읽는 말을 덧붙인 것이라 빼고도 부른다.
FOREIGN = r"\s*[(（]\s*[A-Za-z\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff][A-Za-z\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\s]*[)）]"
FOREIGN_NOTE = re.compile(rf"(?<=[가-힣]){FOREIGN}|{FOREIGN}(?=\s*[가-힣])")
# 상품명 앞에 붙여 쓰는 은행 브랜드. 은행 이름과 별칭에서 "은행"을 뺀 말도 브랜드로 본다.
BRANDS = {
    "국민은행": ("KB",), "농협은행": ("NH",), "중소기업은행": ("IBK",), "한국산업은행": ("KDB",),
    "한국스탠다드차타드은행": ("SC",), "수협은행": ("Sh",), "전북은행": ("JB",), "부산은행": ("BNK",),
    "경남은행": ("BNK",), "아이엠뱅크": ("iM", "DGB"),
}
# 이런 말로만 된 상품명은 은행명이 함께 있어야 연결한다. 지점 이름과 금리 방식도 일반 명칭으로 본다.
GENERIC = re.compile(
    r"(?:정기|예금|적금|적립식|적립|자유식|자유|정액|거치식|일반|기업|복리|단리|회전식|회전|예탁금|부금|통장|파킹통장|"
    r"상품|변동금리|변동|단위|개월|년|월수|단기|자동연장|안심|플러스|plus|"
    r"인터넷|모바일|비대면|대면|창구|스마트폰|스마트|온라인|뱅킹|전용|앱|전지점|지점|본점|"
    r"서울|부산|울산|창원|진주|통영|거제|강남|강릉|춘천|천안|평촌|부천|sb|b|e|m|i|s|\d)+")
SHORT_NAME = 4  # 이보다 짧은 이름은 보통 낱말과 겹치기 쉬워 은행명이 있어야 연결한다.
UNKNOWN_BANK = re.compile(r"[가-힣A-Za-z]{1,12}(?:은행|뱅크)")
NOT_A_BANK = re.compile(
    r"(?:.*(?:시중|저축|인터넷|인터넷전문|지방|국책|특수|외국계|상업)|주거래|거래|일반|해당|타|각|이|그|어느|여러|"
    r"대형|주요|중앙|한국|국내|모바일|온라인)(?:은행|뱅크)")
PARTICLE = re.compile(
    r"(?:으로|에서|보다|처럼|이며|이고|입니다|이나|은|는|이|가|의|을|를|도|로|과|와|에|만|나)(?![가-힣A-Za-z0-9])")
OTHER_PRODUCT = re.compile(r"\s*(?:\+|플러스|plus\b|Ⅱ|II\b|시즌|\d+차|[2-9](?![\d.%개년차]))", re.I)
CANCELLED = re.compile(r"아님|아니라|아닌|종료")
MARKER = re.compile(r"^\s*(?:[-*+•·▶■●◦○□]\s+|\d{1,2}[.)]\s+|>\s*)*")
STRUCTURAL = re.compile(r"^\s*(?:#{1,6}\s|\d{1,2}[.)]\s|\*\*[^*]{1,60}\*\*\s*:?\s*$|[\[【■▶●◎])")
CONTINUED = re.compile(r"(?:연\s*)?(?:최고|기본|최대|적용\s*금리|금리|이율|연\s*\d)")
SIDE_RATE = re.compile(r"(?:우대|가산|추가|세후|중도|만기\s*후)")
SENTENCE_END = re.compile(r"(?:[.!?。]|다|요)[\s*)\"'”’]*$")
# 금리가 있어도 상품 이야기가 아닌 줄
NOT_A_PRODUCT = re.compile(r"세율|소득세|세금|물가|예금자\s*보호")
PRODUCT_WORD = re.compile(r"예금|적금|전세")
LOAN_CONTINUED = re.compile(r"(?:연\s*)?(?:평균|최저)")
OTHER_LOAN_LINE = re.compile(r"(?:연\s*)?(?:최고|기본|최대)")
TERM_LINE = re.compile(r"(?:가입\s*)?(?:기간|만기)\s*[:：]")
DEPOSIT_LABELS = ("최고금리", "기본금리", "금리")
LOAN_LABELS = ("평균금리", "최저금리")


@dataclass(frozen=True)
class Item:
    """공시 상품에 연결한 금리 하나."""

    claim: Claim
    product: Product  # 비교할 공시. 전세대출은 은행 단위다.
    base_rate: Decimal | None = None  # 최고금리와 함께 말한 기본금리
    by_channel: bool = False
    codes: frozenset[str] = frozenset()  # 이 이름이 가리킬 수 있는 공시 상품 코드
    written: tuple[str, ...] = ()  # 답변에 적힌 상품 이름


@dataclass(frozen=True)
class Unmatched:
    text: str
    reason: str


@dataclass(frozen=True)
class Report:
    items: tuple[Item, ...]
    unmatched: tuple[Unmatched, ...]
    omitted: int = 0  # 개수 제한으로 빠진 결과 수


@dataclass(frozen=True)
class Mention:
    start: int
    end: int
    companies: frozenset[str]


def clean(text: str) -> str:
    """줄바꿈을 맞추고, 정규식을 느리게 만드는 긴 공백·기호 반복을 줄인다."""
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n")).replace("％", "%")
    text = re.sub(r"[^\S\t\n]{2,}", " ", text)
    text = re.sub(r"\t{10,}", "\t", text)
    return re.sub(r"([*~\-–—〜～])\1{2,}", r"\1\1", text)


def has_rate(text: str) -> bool:
    return RATE.search(clean(text)) is not None


class _Names:
    """정규화한 이름을 긴 것부터 찾는 사전."""

    def __init__(self, names: dict[str, set]):
        self.names = names
        self.lengths = sorted({len(n) for n in names}, reverse=True)

    def scan(self, line: str):
        """(원문 시작, 원문 끝, 이름). 같은 자리에서는 긴 이름이 먼저 나온다."""
        text, positions = _locate(line)
        for start in range(len(text)):
            for length in self.lengths:
                name = text[start:start + length]
                if len(name) == length and name in self.names:
                    yield positions[start], positions[start + length - 1] + 1, name


def _longest(found) -> list[tuple[int, int, str]]:
    picked = []
    for item in sorted(found, key=lambda m: (m[0], -m[1])):
        if not picked or item[0] >= picked[-1][1]:
            picked.append(item)
    return picked


def _family(name: str) -> str:
    """판매 채널과 지급 방식 괄호를 뺀 이름."""
    while CHANNEL.search(name):
        name = CHANNEL.sub("", name)
    return name


def _bank_name(product: Product) -> str:
    return product.bank.replace("주식회사", "").strip()


def _without_brand(name: str, bank: str) -> set[str]:
    """은행 이름이나 브랜드로 시작하는 상품명에서 그 부분을 뺀 이름."""
    names = (bank, *BANK_ALIASES.get(bank, ()))
    brands = {*names, *(re.sub(r"(?:저축은행|은행|뱅크)$", "", n) for n in names), *BRANDS.get(bank, ())}
    text, positions = _locate(name)
    rest = set()
    for brand in map(_normalize, brands):
        if len(brand) >= 2 and text.startswith(brand) and len(text) > len(brand):
            tail = name[positions[len(brand) - 1] + 1:]
            # "하나의정기예금"처럼 조사로 이어지면 브랜드를 떼어 낼 수 없다.
            if not tail.startswith("의"):
                rest.add(_normalize(tail))
    return rest


def _aliases(products: list[Product]) -> tuple[dict[str, set[Product]], set[str]]:
    """별칭마다 가리키는 상품과, 은행명이 함께 있어야만 쓰는 별칭."""
    registered = {(c.company, c.code): ALIASES[c.slug] for c in CLAIMS if c.kind != "loan"}
    full: dict[str, set[Product]] = {}
    owners: dict[tuple[str, str], set[str]] = {}  # (회사, 이름)이 가리키는 상품 계열
    short: list[tuple[str, Product, str, bool]] = []
    for p in products:
        name = re.sub(r"\s+", " ", p.name).strip()
        family = _normalize(_family(name))
        for alias in {_normalize(name), family}:
            full.setdefault(alias, set()).add(p)
            owners.setdefault((p.company, alias), set()).add(family)
        bases = {name, _family(name)}
        bases |= {_family(FOREIGN_NOTE.sub("", base)) for base in list(bases)}
        bases |= {base.removesuffix("통장").rstrip() for base in list(bases)}
        variants = {_normalize(base) for base in bases} | set(registered.get((p.company, p.code), ()))
        branded = set().union(*(_without_brand(base, _bank_name(p)) for base in bases))
        for alias, needs_bank in [(a, False) for a in variants] + [(a, True) for a in branded - variants]:
            if alias not in (_normalize(name), family):
                short.append((alias, p, family, needs_bank))
                owners.setdefault((p.company, alias), set()).add(family)
    needs = set()
    for alias, p, family, needs_bank in short:
        # 줄인 이름이 같은 회사의 다른 상품과 겹치면 쓰지 않는다.
        if owners[p.company, alias] == {family}:
            full.setdefault(alias, set()).add(p)
            if needs_bank:
                needs.add(alias)
    return {a: found for a, found in full.items() if len(a) >= 2}, needs


class _Index:
    def __init__(self, listing: Listing):
        banks: dict[str, set[str]] = {}
        self.loans = {p.company: p for p in listing.products if p.kind == "loan"}
        for p in listing.products:
            bank = _bank_name(p)
            for alias in (bank, *BANK_ALIASES.get(bank, ())):
                banks.setdefault(_normalize(alias), set()).add(p.company)
        products, needs_bank = _aliases([p for p in listing.products if p.kind != "loan"])
        banks.pop("", None)
        self.banks = _Names(banks)
        self.products = _Names(products)
        self.common = {alias for alias in products if GENERIC.fullmatch(alias)}  # 일반 명칭
        self.generic = self.common | needs_bank | {  # 은행명이 있어야 연결하는 이름
            alias for alias, found in products.items()
            if len(alias) < SHORT_NAME or len({p.company for p in found}) > 1
        }
        self.branded = needs_bank

    def bank_mentions(self, line: str) -> list[Mention]:
        """아는 은행과, 이름이 은행 꼴인데 공시 목록에 없는 곳(companies가 빈 집합)."""
        known = [Mention(s, e, frozenset(self.banks.names[n])) for s, e, n in _longest(self.banks.scan(line))]
        for match in UNKNOWN_BANK.finditer(line):
            overlaps = any(match.start() < m.end and m.start < match.end() for m in known)
            if not overlaps and not NOT_A_BANK.fullmatch(match.group()):
                known.append(Mention(match.start(), match.end(), frozenset()))
        return sorted(known, key=lambda m: m.start)

    def product_mentions(self, line: str, banks: list[Mention]) -> list[tuple[int, int, str]]:
        found = []
        for start, end, name in self.products.scan(line):
            before = line[start - 1] if start else ""
            after = line[end:end + 12]
            if before.isalnum() and (name in self.branded or not any(b.end == start for b in banks)):
                continue
            if before == "-" and start > 1 and line[start - 2].isalnum():
                continue
            if after[:1].isalnum() and not PARTICLE.match(after):
                continue
            if OTHER_PRODUCT.match(after):
                continue
            if name in self.generic and not self._stands_alone(line, start, banks):
                continue
            found.append((start, end, name))
        return _longest(found)

    @staticmethod
    def _stands_alone(line: str, start: int, banks: list[Mention]) -> bool:
        """일반 명칭 앞에 다른 상품 이름의 일부처럼 보이는 말이 없는가."""
        head = line[max(0, start - SPAN):start].rstrip(" \t*`\"'“”‘’「『【[(")
        if not head or re.fullmatch(r"\s*(?:[-+•·>#]\s*)*(?:\d{1,2}[.)])?", head):
            return True
        if head[-1] in ":：|,/·\t>":
            return True
        if head[-1] == "-" and (len(head) == 1 or head[-2] in " \t"):
            return True
        offset = max(0, start - SPAN)
        trimmed = head.rstrip(" *)]」』】")
        trimmed = re.sub(r"(?:에서는|에서|의|은|는|에)$", "", trimmed).rstrip(" *)]」』】")
        return any(b.companies and b.end == offset + len(trimmed) for b in banks)


def _is_heading(line: str) -> bool:
    """제목 줄: 마크다운 제목·번호·굵은 글씨 줄, 또는 금리가 없는 짧은 줄."""
    stripped = line.strip()
    if not stripped or "|" in stripped or "\t" in stripped:
        return False
    if STRUCTURAL.match(line):
        return len(stripped) <= 80 and not stripped.endswith(("다.", "요."))
    return len(stripped) <= 40 and not RATE.search(stripped) and not stripped.endswith(("다.", "요.", "."))


def _ends_block(line: str) -> bool:
    """금리가 없는 줄이 앞 상품의 이어지는 설명을 끊는가."""
    if STRUCTURAL.match(line):
        return True
    body = MARKER.sub("", line).strip(" *")
    if ":" in body or "：" in body:
        return False
    if body.endswith(("예금", "적금", "통장", "부금")):
        return True
    # 다른 상품 이름일 수 있는 줄: 문장으로 끝나지 않는 글머리표 줄과 짧은 줄
    bullet = MARKER.match(line).group().strip()
    return not SENTENCE_END.search(body) and (bool(bullet) or len(body) <= 40)


def _found_rates(text: str) -> bool:
    return next(_rates(text[:SPAN]), None) is not None


def _written(line: str, start: int, end: int) -> str:
    """답변에 적힌 그대로의 이름. 이름에 딸린 괄호가 잘리지 않게 넓힌다."""
    for opening, closing in ("()", "[]", "（）"):
        if line[start:end].count(opening) > line[start:end].count(closing) and line[end:end + 1] == closing:
            end += 1
        if line[start:end].count(closing) > line[start:end].count(opening) and line[start - 1:start] == opening:
            start -= 1
    return line[start:end]


class _Reader:
    def __init__(self, listing: Listing):
        self.index = _Index(listing)
        self.records: dict[tuple, dict] = {}  # 연결한 상품마다 나온 금리와 원문 줄
        self.unmatched: list[tuple[int, str, str]] = []

    def miss(self, number: int, line: str, reason: str = NOT_FOUND):
        """비교하지 않은 줄. 상품 이야기로 보이는 줄만 목록에 올린다."""
        if reason != CONFLICT and not self._about_product(line):
            return
        text = " ".join(line.split()).strip("| ")
        if len(text) > LINE_WIDTH:
            text = text[:LINE_WIDTH - 1] + "…"
        self.unmatched.append((number, text, reason))

    def _about_product(self, line: str) -> bool:
        line = line[:SPAN * 2]
        if NOT_A_PRODUCT.search(line):
            return False
        return bool(PRODUCT_WORD.search(line) or self.index.bank_mentions(line)
                    or next(self.index.products.scan(line), None))

    def add(self, key: tuple, products: list[Product], rate: Decimal, label: str, number: int, line: str,
            written: str = ""):
        record = self.records.setdefault(
            key, {"products": products, "rates": {}, "lines": {}, "written": {}, "order": len(self.records)})
        if written:
            record["written"][written] = None
        record["rates"].setdefault(label, set()).add(rate)
        record["lines"][number] = line

    def candidates(self, name: str, banks: frozenset[str] | None) -> tuple[tuple, list[Product]] | None:
        """banks가 None이면 은행명이 없는 경우, 빈 집합이면 목록에 없는 은행이다."""
        found = self.index.products.names[name]
        if banks is None:
            if name in self.index.generic:
                return None
        else:
            found = {p for p in found if p.company in banks}
        keys = {(p.kind, p.company) for p in found}
        if len(keys) != 1:
            return None
        products = sorted(found, key=lambda p: p.code)
        return (*keys.pop(), frozenset(p.code for p in products)), products

    def read(self, text: str):
        columns: list[str] = []
        header: list[str] = []
        previous_line = ""
        table_bank: frozenset[str] | None = None
        table_loan = False
        heading: frozenset[str] | None = None  # 바로 위 제목 줄의 은행
        block: dict | None = None  # 제목 줄 상품 아래로 이어지는 금리
        for number, line in enumerate(text.split("\n")):
            if not line.strip() or re.fullmatch(r"[\s|:\-–—=*_#]+", line):
                continue
            delimiter = "|" if "|" in line else "\t" if "\t" in line else ""
            cells = (line.strip().strip("|").split("|") if delimiter == "|" else line.split("\t")) if delimiter else []
            banks = self.index.bank_mentions(line)
            companies = frozenset().union(*(b.companies for b in banks)) if banks else None
            has = RATE.search(line) is not None
            prior, previous_line = previous_line, line

            if not delimiter:
                columns = []
            elif not has:
                labels = _header([c[:SPAN] for c in cells])
                if "금리" in line or any(labels):
                    if not columns:
                        table_bank = heading
                        # 표 바로 위 제목이나 문장이 전세 이야기면 전세대출 표로 본다.
                        table_loan = "전세" in prior and not re.search(r"예금|적금", line)
                    columns, header, block = labels, cells, None
                    table_loan = table_loan or "전세" in line
                    heading = None
                    continue

            mentions = self.index.product_mentions(line, banks)
            names_bank = bool(banks)
            banks = [b for b in banks if not any(s <= b.start and b.end <= e for s, e, _ in mentions)]
            above = table_bank if delimiter and columns else heading
            title = _is_heading(line)
            heading = companies if title and names_bank else None

            if block and not mentions and not names_bank and not delimiter:
                if self._continue(block, number, line, has, title):
                    continue
            block = None

            if "전세" in line or (delimiter and columns and table_loan and not mentions):
                if has:
                    self._loan(number, line, banks, cells, columns)
                if title and companies and len(companies) == 1 and not delimiter:
                    block = {"loan": next(iter(companies)), "line": line}
                continue
            if not mentions:
                if has and (_found_rates(line) or _other_period(line[:SPAN])):
                    self.miss(number, line, OTHER_TERM if _other_period(line[:SPAN]) else NOT_FOUND)
                continue
            if delimiter and columns:
                self._row(number, line, cells, header, columns, mentions, banks, above)
                continue

            used, reason = False, ""
            for i, (start, end, name) in enumerate(mentions):
                previous = mentions[i - 1][1] if i else 0
                following = mentions[i + 1][0] if i + 1 < len(mentions) else len(line)
                bank = self._bank_for(banks, previous, start, len(mentions), above)
                match = self.candidates(name, bank)
                if match is None:
                    continue
                stop = min([following, end + SPAN] + [b.start for b in banks if b.start >= end])
                segment = line[end:stop]
                lead = line[max(previous, start - SPAN):start].rsplit("%", 1)[-1]
                context = lead + " " + segment
                if _other_period(context):
                    reason = OTHER_TERM
                    continue
                if CANCELLED.search(context):
                    continue
                for before, rate in _rates(segment):
                    label = _label_in(before) or "금리"
                    if label in DEPOSIT_LABELS:
                        self.add(*match, rate, label, number, line, _written(line, start, end))
                        used = True
                if len(mentions) == 1 and title:
                    block = {"match": match, "line": line, "other_term": False, "written": _written(line, start, end)}
                    used = used or not has
            if has and not used and (_found_rates(line) or reason or mentions):
                self.miss(number, line, reason or NOT_FOUND)

    @staticmethod
    def _bank_for(banks, previous, start, count, above) -> frozenset[str] | None:
        """이 상품의 은행. 없으면 None, 여러 곳이라 알 수 없거나 목록에 없으면 빈 집합."""
        if not banks:
            return above
        lead = {b.companies for b in banks if previous <= b.start < start}
        if count == 1:
            lead = {b.companies for b in banks}
        elif not lead and len({b.companies for b in banks}) == 1 and banks[0].start < start:
            lead = {banks[0].companies}
        return lead.pop() if len(lead) == 1 else frozenset()

    def _continue(self, block: dict, number: int, line: str, has: bool, title: bool) -> bool:
        """제목 줄 아래의 이어지는 줄이면 처리하고 True."""
        body = MARKER.sub("", line).replace("**", "").strip()
        if not has:
            if STRUCTURAL.match(line) or _ends_block(line):
                return False
            if TERM_LINE.match(body) and _other_period(body[:SPAN]) and not re.search(r"12\s*개월|(?<!\d)1\s*년", body[:SPAN]):
                block["other_term"] = True
            return True
        if SIDE_RATE.match(body):
            return True
        loan = "loan" in block
        if loan and OTHER_LOAN_LINE.match(body):
            return True
        if not (LOAN_CONTINUED if loan else CONTINUED).match(body):
            return False
        segment = body[:SPAN]
        context = f"{MARKER.sub('', block['line']).replace('**', '').strip('# ')} / {body}"
        if block.get("other_term") or _other_period(segment):
            self.miss(number, context, OTHER_TERM)
            return True
        if CANCELLED.search(segment):
            self.miss(number, context)
            return True
        for before, rate in _rates(segment):
            label = _label_in(before) or "금리"
            if loan:
                product = self.index.loans.get(block["loan"])
                if product and label in LOAN_LABELS:
                    self.add(("loan", product.company, frozenset()), [product], rate, label, number, context)
            elif label in DEPOSIT_LABELS:
                self.add(*block["match"], rate, label, number, context, block["written"])
        return True

    def _row_names(self, line, cells, header, columns, mentions, banks) -> set[str]:
        """이 행의 상품명. 고유한 이름이 있으면 다른 칸의 일반 명칭은 상품으로 보지 않는다."""
        specific = {name for _, _, name in mentions if name not in self.index.common}
        if specific:
            return specific
        delimiter = "|" if "|" in line else "\t"
        skipped = 1 if delimiter == "|" and line.lstrip().startswith("|") else 0

        def cell_of(position: int) -> int:
            return line[:position].count(delimiter) - skipped

        rate_at = next((i for i, column in enumerate(columns) if column), 0)
        bank_at = max((cell_of(b.start) for b in banks), default=0)
        product_columns = {i for i, title in enumerate(header) if "상품" in title}
        usable = [
            (cell_of(start), name) for start, _, name in mentions
            if bank_at <= cell_of(start) < rate_at and (not product_columns or cell_of(start) in product_columns)
        ]
        if not usable:
            return set()
        at, name = max(usable)
        # 일반 명칭과 금리 사이에 다른 글이 있으면 그쪽이 상품명일 수 있다.
        between = (c.strip(" *") for c in cells[at + 1:rate_at])
        if any(c and not re.fullmatch(r"(?:12\s*개월|1\s*년|-)", c) for c in between):
            return set()
        return {name}

    def _row(self, number, line, cells, header, columns, mentions, banks, above):
        """표의 한 행. 머리글과 같은 열의 숫자를 짝짓는다."""
        rates = []
        # 칸이 빠졌거나 많은 행은 머리글과 어긋날 수 있어 열 이름으로 금리 종류를 정하지 않는다.
        aligned = len(cells) == len(columns)
        for cell, column in zip(cells, columns):
            if column:
                for before, rate in _rates(cell[:SPAN]):
                    label = _label_in(before) or (column if aligned else "금리")
                    if label in DEPOSIT_LABELS:
                        rates.append((rate, label))
        if not rates:
            return
        if _other_period(line[:SPAN * 2]):
            self.miss(number, line, OTHER_TERM)
            return
        if banks:
            found = {b.companies for b in banks}
            bank = found.pop() if len(found) == 1 else frozenset()
        else:
            bank = above
        names = self._row_names(line, cells, header, columns, mentions, banks)
        name = names.pop() if len(names) == 1 else None
        match = self.candidates(name, bank) if name else None
        if match is None or CANCELLED.search(line[:SPAN * 2]):
            self.miss(number, line)
            return
        written = next(_written(line, start, end) for start, end, found in mentions if found == name)
        for rate, label in rates:
            self.add(*match, rate, label, number, line, written)

    def _loan(self, number, line, banks, cells, columns):
        """전세대출은 은행 단위로, 평균금리나 최저금리만 쓴다."""
        found: list[tuple[str, Decimal, str]] = []
        other_term = _other_period(line[:SPAN * 2])
        if cells and columns:
            companies = {b.companies for b in banks}
            if len(companies) == 1:
                for cell, column in zip(cells, columns):
                    if column:
                        for before, rate in _rates(cell[:SPAN]):
                            found += [(c, rate, _label_in(before) or (column if len(cells) == len(columns) else ""))
                                      for c in next(iter(companies))]
        else:
            for i, bank in enumerate(banks):
                following = banks[i + 1].start if i + 1 < len(banks) else len(line)
                segment = line[bank.end:min(following, bank.end + SPAN)]
                for index, (before, rate) in enumerate(_rates(segment)):
                    label = _label_in(before)
                    if not label and index == 0:
                        head = line[:bank.start][-SPAN:]
                        earlier = {word for word in ("평균", "최저") if word in head}
                        label = earlier.pop() + "금리" if len(earlier) == 1 else ""
                    found += [(c, rate, label) for c in bank.companies]
        used = False
        if not other_term and not CANCELLED.search(line[:SPAN * 2]):
            for company, rate, label in found:
                product = self.index.loans.get(company)
                if product and label in LOAN_LABELS:
                    self.add(("loan", company, frozenset()), [product], rate, label, number, line)
                    used = True
        if not used and (_found_rates(line) or other_term):
            self.miss(number, line, OTHER_TERM if other_term else NOT_FOUND)

    def report(self) -> Report:
        items = []
        conflicts = []
        for (kind, company, codes), record in sorted(self.records.items(), key=lambda r: r[1]["order"]):
            rates = record["rates"]
            if any(len(values) > 1 for values in rates.values()):
                conflicts += [(number, line) for number, line in record["lines"].items()]
                continue
            order = LOAN_LABELS if kind == "loan" else DEPOSIT_LABELS
            label = next(name for name in order if name in rates)
            rate = next(iter(rates[label]))
            products = record["products"]
            comparable = [p for p in products if p.found]
            product = max(comparable, key=lambda p: (p.found.high, p.found.low)) if comparable else products[0]
            claim = Claim(
                kind, "", re.sub("주식회사", "", product.bank).strip(), " ".join(product.name.split()),
                rate, label, (), product.group, company, product.code)
            base = next(iter(rates["기본금리"])) if label == "최고금리" and "기본금리" in rates else None
            items.append(Item(claim, product, base, len({(p.found.low, p.found.high) for p in comparable}) > 1,
                              codes, tuple(record["written"])))
        for number, line in conflicts:
            self.miss(number, line, CONFLICT)
        unmatched, seen = [], set()
        for number, text, reason in sorted(self.unmatched, key=lambda u: (u[2] == NOT_FOUND, u[0])):
            if number not in seen:
                seen.add(number)
                unmatched.append((number, Unmatched(text, reason)))
        return Report(
            tuple(items[:MAX_RESULTS]),
            tuple(u for _, u in sorted(unmatched[:MAX_UNMATCHED], key=lambda u: u[0])),
            max(0, len(items) - MAX_RESULTS))


def extract(text: str, listing: Listing) -> Report:
    reader = _Reader(listing)
    reader.read(clean(text))
    return reader.report()
