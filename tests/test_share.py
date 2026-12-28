"""공유 이미지와 공유 버튼."""

from dataclasses import replace
from decimal import Decimal
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from web import fss, genrank, share
from web.app import app
from web.claims import BY_KEY, CLAIMS

client = TestClient(app)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(claim):
        raise fss.Unavailable("test")

    monkeypatch.setattr(fss, "lookup", blocked)
    monkeypatch.setattr(genrank, "get_catalog", lambda: genrank.MANUAL)


def png(path):
    r = client.get(path)
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.headers["Cache-Control"] == "public, max-age=3600"
    image = Image.open(BytesIO(r.content))
    assert (image.format, image.size) == ("PNG", (1200, 630))
    return image


@pytest.mark.parametrize("claim", CLAIMS, ids=lambda c: c.slug)
def test_every_product_has_an_image(claim):
    png(f"/share/{claim.kind}/{claim.slug}/10000000000.png")


def test_image_never_asks_for_disclosure(monkeypatch):
    def forbidden(claim):
        raise AssertionError("공시를 조회하면 안 된다")

    monkeypatch.setattr(fss, "lookup", forbidden)
    png("/share/deposit/busan-special/10000000.png")


def test_long_name_stays_inside_the_image(monkeypatch):
    name = "아주 긴 이름의 " * 8 + "우대금리특별판매정기예금" * 4
    face = share.font(46, True)
    rows = share.wrap(name, face)
    assert len(rows) == 2 and rows[-1].endswith("…")
    assert all(face.getlength(row) <= share.WIDTH for row in rows)

    item = replace(BY_KEY["deposit", "busan-special"], product=name)
    monkeypatch.setattr(genrank, "get_catalog", lambda: genrank.Catalog((item,), item.week, "manual"))
    image = png("/share/deposit/busan-special/10000000.png")
    right = image.crop((1200 - share.MARGIN + 4, 0, 1200, 630))
    assert len(right.getcolors()) == 1  # 오른쪽 여백에 글자가 넘어오지 않는다.


@pytest.mark.parametrize("path, status", [
    ("deposit/none/1000", 404), ("deposit/busan-special/0", 422), ("deposit/busan-special/abc", 422),
])
def test_image_errors(path, status):
    assert client.get(f"/share/{path}.png").status_code == status


def test_font_has_every_character_in_use():
    for bold in (False, True):
        face = share.font(40, bold)
        missing = bytes(face.getmask(chr(0x10FFFD)))
        used = "".join(c.title for c in CLAIMS) + "AI가 말한 최고금리 이 금리, 나도 받을 수 있을까? 매달 억 만 원 …·%"
        assert [ch for ch in set(used) if ch != " " and bytes(face.getmask(ch)) == missing] == []
    assert sum(path.stat().st_size for path in share.FONTS.glob("*.ttf")) < 3_000_000
    assert "SIL OPEN FONT LICENSE Version 1.1" in (share.FONTS / "OFL.txt").read_text(encoding="utf-8")


def og_image(path):
    return client.get(path).text.split('property="og:image" content="')[1].split('"')[0]


def test_product_page_points_to_its_image():
    base = "https://nae-ija.vercel.app"
    assert og_image("/deposit/busan-special/10000000") == f"{base}/share/deposit/busan-special/10000000.png?v=2026-12-20-4.20"
    for path in ("/deposit", "/check", "/week", "/calc"):
        assert og_image(path) == f"{base}/static/share.png"
    text = client.get("/deposit").text
    assert 'id="share" data-path="/deposit/busan-special/10000000"' in text and "링크 공유" in text


def test_share_button_handles_cancel():
    js = client.get("/static/fan.js").text
    assert "navigator.share" in js and "AbortError" in js and "clipboard.writeText(url)" in js
