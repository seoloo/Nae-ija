"""AI 답변에서 뽑은 금리 주장. 원문은 싣지 않고 상품, 금리, 출처만 둔다.

자동 수집(pipeline)이 생기기 전까지 2026-12-20 주 답변을 사람이 읽고 옮긴 것이다.
"""

from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import quote

WEEK = "2026-12-20"
GENRANK = "https://www.genrank.com/ko-kr/q/"
BRAND = "https://www.genrank.com/ko-kr/e/"
SAVING_Q = GENRANK + "financial-banks-transactional-general"
LOAN_Q = GENRANK + "financial-loans-transactional-general-2"

BANK, SAVINGS_BANK = "020000", "030300"
# GenRank의 두 질문 화면에서 연결을 확인한 은행 페이지. 없는 은행은 질문 링크만 쓴다.
BRAND_SLUGS = {
    "국민은행": "kb국민은행", "농협은행": "nh농협은행", "기업은행": "ibk기업은행", "산업은행": "kdb산업은행",
    "수협은행": "sh수협은행", "경남은행": "bnk경남은행", "SC제일은행": "sc제일은행", "iM뱅크": "im뱅크",
    "HB저축은행": "hb저축은행", "OK저축은행": "ok저축은행",
} | {name: name for name in (
    "우리은행", "하나은행", "신한은행", "부산은행", "광주은행", "제주은행", "전북은행", "케이뱅크", "카카오뱅크", "토스뱅크",
    "예가람저축은행", "웰컴저축은행", "애큐온저축은행", "키움저축은행", "동양저축은행", "청주저축은행", "참저축은행",
    "안국저축은행", "안양저축은행", "대한저축은행", "더블저축은행", "상상인저축은행",
)}


@dataclass(frozen=True)
class Claim:
    kind: str
    slug: str
    bank: str
    product: str
    rate: Decimal
    rate_label: str
    models: tuple[str, ...]
    group: str
    company: str  # 금융감독원 금융회사 코드
    code: str = ""  # 금융상품 코드. 전세대출은 은행 단위 주장이라 비운다.

    week: str = WEEK  # 이 금리를 확인한 측정 주
    origin: str = "manual"  # "api"는 GenRank API 응답, "manual"은 이전 기록

    @property
    def source(self) -> str:
        return LOAN_Q if self.kind == "loan" else SAVING_Q

    @property
    def brand(self) -> str:
        """이 은행의 GenRank 페이지. 확인하지 못한 은행이면 빈 문자열."""
        slug = BRAND_SLUGS.get(self.bank)
        return BRAND + quote(slug) if slug else ""

    @property
    def title(self) -> str:
        return f"{self.bank} {self.product}"


def _c(kind, slug, bank, product, rate, label, models, group, company, code=""):
    return Claim(kind, slug, bank, product, Decimal(rate), label, models, group, company, code)


CLAIMS = [
    _c("deposit", "busan-special", "부산은행", "더(The) 특판 정기예금", "4.20", "최고금리", ("네이버 AI 탭",), BANK, "0010017", "01030500560002"),
    _c("deposit", "suhyup-first", "수협은행", "Sh첫만남우대예금", "4.16", "최고금리", ("Claude Haiku 5.5",), BANK, "0014807", "10120116100011"),
    _c("deposit", "jeonbuk-123", "전북은행", "JB 123 정기예금", "4.20", "최고금리", ("Google AI 개요", "네이버 AI 탭"), BANK, "0010022", "10-01-20-024-0059-0000"),
    _c("deposit", "sc-egreen", "SC제일은행", "e-그린세이브예금", "4.25", "최고금리", ("GPT-6 Luna", "Claude Haiku 5.5", "네이버 AI 탭"), BANK, "0010002", "00320342"),
    _c("deposit", "jeonbuk-direct", "전북은행", "JB 다이렉트예금통장", "4.03", "기본금리", ("GPT-6 Luna", "Google AI 개요"), BANK, "0010022", "10-01-20-024-0046-0000"),
    _c("savings", "gyeongnam-omyeon", "경남은행", "오면우대! 하면우대! 정기적금", "7.00", "최고금리", ("Google AI 개요",), BANK, "0010024", "21001292"),
    _c("savings", "yegaram-pink", "예가람저축은행", "핑크스파이더스 V6 적금", "15.00", "최고금리", ("Google AI 개요",), SAVINGS_BANK, "0011551", "310024"),
    _c("savings", "welcome-likit", "웰컴저축은행", "웰뱅 라이킷 적금", "14.00", "최고금리", ("Google AI 개요",), SAVINGS_BANK, "0013350", "1130313563"),
    _c("savings", "kdb-free", "산업은행", "KDB 자유적금", "4.05", "금리", ("GPT-6 Luna",), BANK, "0010030", "03700"),
    _c("loan", "hana", "하나은행", "전세대출", "4.04", "평균금리", ("Claude Haiku 5.5", "Google AI 개요", "네이버 AI 탭"), BANK, "0013909"),
    _c("loan", "nonghyup", "농협은행", "전세대출", "3.65", "최저금리", ("GPT-6 Luna",), BANK, "0013175"),
]

BY_KEY = {(c.kind, c.slug): c for c in CLAIMS}
