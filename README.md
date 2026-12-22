# 내 이자 (Nae-ija)

**AI가 말한 금리, 내 돈으로 계산하면**

AI는 예금을 추천할 때 우대조건을 다 채워야 받는 최고금리를 자주 말합니다. 내 이자는 AI가 말한 예금, 적금, 전세대출 금리를 금융감독원 공시와 견주고, 내 금액으로 이자가 얼마나 달라지는지 보여 줍니다.

바로 써 보기: https://nae-ija.vercel.app

GenRank.com 개발·영상 공모전 2027 출품작으로 만들고 있습니다.

## 지금 되는 것

- AI가 말한 금리와 공시 기본금리(전세대출은 공시 평균금리)의 1년 이자 차이
- 은행이 공시한 우대조건과 가입 한도 표시
- 상품과 금액별 고유 주소 (예: `/deposit/busan-special/10000000`)
- 금리 두 개를 직접 넣는 계산기 (`/calc`)

AI가 말한 금리 11건은 2026년 12월 20일 주 답변을 직접 읽고 `web/claims.py`에 옮긴 것입니다.

## 만들 것

- GenRank API v2에서 AI 답변 속 금리를 매주 수집
- 수집한 금리와 공시 상품을 자동으로 연결
- dbt 모델과 데이터 테스트

## 실행

[uv](https://docs.astral.sh/uv/)가 필요합니다.

```sh
uv sync
cp .env.example .env   # FSS_API_KEY를 채운다
uv run --env-file .env uvicorn web.app:app --reload
uv run pytest
```

금융감독원 인증키는 [금융상품한눈에](https://finlife.fss.or.kr/finlife/api/finlifeApiKey/list.do?menuNo=700034)에서 받습니다. 키가 없어도 실행되지만 공시 금리 대신 안내 문구가 나옵니다.

## 구조

| 폴더 | 역할 |
|---|---|
| `web/` | FastAPI 웹 화면과 이자 계산 |
| `pipeline/` | 답변 수집 (구현 전) |
| `dbt/` | 데이터 모델 (구현 전) |
| `tests/` | 테스트 |

## 데이터와 한계

- AI 답변 출처: GenRank.com ([예적금](https://www.genrank.com/ko-kr/q/financial-banks-transactional-general), [전세대출](https://www.genrank.com/ko-kr/q/financial-loans-transactional-general-2))
- 공시 금리는 "금융상품통합비교공시시스템(금융감독원) 금융회사 상품정보"를 사용합니다. 약관에 따라 저장하지 않고 화면을 열 때마다 조회합니다.
- 전세대출은 AI가 말한 금리와 공시 평균금리의 시점, 집계 기준이 다를 수 있습니다.
- 실제 금리는 개인 조건에 따라 다릅니다. 이 서비스는 금융 상품을 추천하거나 중개하지 않습니다.

## 사용한 AI 도구

기획과 코드 작성에 Claude Code를 사용했습니다.
