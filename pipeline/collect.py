"""주 단위 구조화 주장 스냅샷 갱신 (GenRank 원문·금감원 공시 저장 금지).

실행: uv run --env-file .env python -m pipeline.collect
"""
from web import genrank


def main() -> int:
    catalog = genrank.get_catalog()
    if catalog.origin != "api" or catalog.stale:
        print("최신 AI 측정 주 갱신을 확인하지 못했습니다. 기존 기록은 유지됩니다.")
        return 1
    if genrank.load(genrank._path()) != catalog:
        print("최신 주장을 가져왔지만 스냅샷 저장을 확인하지 못했습니다.")
        return 1
    print(f"{catalog.week} 주 · 확인 가능한 금리 주장 {len(catalog.claims)}건")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
