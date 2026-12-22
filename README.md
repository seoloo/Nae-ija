# 내 이자 (Nae-ija)

**AI가 말한 금리, 내 돈으로 계산하면**

AI가 알려 준 예금·적금·전세대출 금리와 직접 확인한 금리를 넣으면, 내 금액으로 이자가 얼마나 달라지는지 보여 주는 웹 서비스입니다. GenRank.com 개발·영상 공모전 2027 출품작으로 만들고 있습니다.

## 지금 되는 것

- 예금, 적금(단리, 세후)과 전세대출(만기일시상환)의 이자 차이 계산

## 만들 것

- GenRank API v2에서 AI 답변 속 금리를 매주 수집
- 금융감독원 금융상품한눈에 공시 금리와 자동 대조
- dbt 모델과 데이터 테스트

## 실행

[uv](https://docs.astral.sh/uv/)가 필요합니다.

```sh
uv sync
uv run uvicorn web.app:app --reload
uv run pytest
```

지금 화면은 API 키 없이 실행됩니다. 수집 기능에 쓸 키는 `.env.example`을 `.env`로 복사해 채웁니다.

## 구조

| 폴더 | 역할 |
|---|---|
| `web/` | FastAPI 웹 화면과 이자 계산 |
| `pipeline/` | 답변 수집 (구현 전) |
| `dbt/` | 데이터 모델 (구현 전) |
| `tests/` | 테스트 |

## 데이터와 한계

- 첫 화면 예시의 AI 답변 출처: [GenRank.com](https://www.genrank.com/ko-kr/q/financial-loans-transactional-general-2)
- 실제 금리는 개인 조건에 따라 다릅니다. 이 서비스는 금융 상품을 추천하거나 중개하지 않습니다.

## 사용한 AI 도구

기획과 코드 작성에 Claude Code를 사용했습니다.
