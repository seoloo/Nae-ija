"""상품별 공유 이미지.

외부 서버가 이미지를 오래 보관하므로 공시 금리와 이자 차이는 넣지 않는다.
글꼴은 web/fonts/의 Noto Sans KR 부분 글꼴(OFL 1.1)이다.
"""

from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTS = Path(__file__).parent / "fonts"
SIZE = (1200, 630)
MARGIN = 80
WIDTH = SIZE[0] - MARGIN * 2
# fan.css의 색
PAPER, INK, MUTED, RULE, GREEN = "#faf8f3", "#292b28", "#595b51", "#d8d5ca", "#425a44"


@lru_cache(maxsize=32)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / f"NotoSansKR-{'Bold' if bold else 'Regular'}.ttf"), size)


def fit(text: str, size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """한 줄에 들어갈 때까지 글자를 줄인다."""
    while size > 20 and font(size, bold).getlength(text) > WIDTH:
        size -= 2
    return font(size, bold)


def wrap(text: str, face: ImageFont.FreeTypeFont, lines: int = 2) -> list[str]:
    """낱말 단위로 줄을 바꾸고, 한 낱말이 길면 글자에서 끊는다. 넘치면 …로 줄인다."""
    rows = [""]
    for word in text.split():
        joined = f"{rows[-1]} {word}".strip()
        if face.getlength(joined) <= WIDTH:
            rows[-1] = joined
            continue
        if rows[-1]:
            rows.append("")
        for char in word:
            if face.getlength(rows[-1] + char) > WIDTH:
                rows.append("")
            rows[-1] += char
    if len(rows) > lines:
        rows = rows[:lines]
        while rows[-1] and face.getlength(rows[-1] + "…") > WIDTH:
            rows[-1] = rows[-1][:-1]
        rows[-1] += "…"
    return rows


def render(title: str, rate_line: str, amount_line: str, interest_line: str, source: str, loan: bool = False) -> bytes:
    image = Image.new("RGB", SIZE, PAPER)
    draw = ImageDraw.Draw(image)

    draw.text((MARGIN, 44), "내 이자", font=font(34, True), fill=INK)
    size = 56
    face = font(size, True)
    rows = wrap(title, face)
    # 두 줄이면 글자를 조금 줄여 아래 내용의 자리를 지킨다.
    if len(rows) > 1:
        size = 46
        face = font(size, True)
        rows = wrap(title, face)
    y = 112
    for row in rows:
        draw.text((MARGIN, y), row, font=face, fill=INK)
        y += int(size * 1.3)

    draw.text((MARGIN, 252), rate_line, font=fit(rate_line, 40), fill=GREEN)
    draw.text((MARGIN, 320), amount_line, font=fit(amount_line, 32), fill=MUTED)
    draw.text((MARGIN, 364), interest_line, font=fit(interest_line, 68, True), fill=INK)
    draw.line((MARGIN, 478, SIZE[0] - MARGIN, 478), fill=RULE, width=2)
    draw.text((MARGIN, 496), f"이 금리, 나도 {'빌릴' if loan else '받을'} 수 있을까?", font=font(44, True), fill=INK)
    draw.text((MARGIN, 570), source, font=font(24), fill=MUTED)

    out = BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()
