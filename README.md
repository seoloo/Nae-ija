# 내 이자 (Nae-ija)

**AI가 말한 금리, 내 돈으로 계산하면**

AI는 예금을 추천할 때 우대조건을 다 채워야 받는 최고금리를 자주 말합니다. 내 이자는 AI가 말한 예금, 적금, 전세대출 금리를 금융감독원 공시와 견주고, 내 금액으로 이자가 얼마나 달라지는지 보여 줍니다.

바로 써 보기: https://nae-ija.vercel.app

GenRank.com 개발·영상 공모전 2027 출품작으로 만들고 있습니다.

## 지금 되는 것

- 예적금·전세대출 종류와 내 금액을 입력해 비교
- 오만 원권 지폐로 1년 이자를 표현하고 공시 금리 선택에 따라 지폐가 줄거나 늘어나는 화면
- AI가 말한 금리와 공시 기본금리(전세대출은 공시 평균금리)의 1년 이자 차이
- 공시 기본·최고금리 시나리오와 우대조건 원문, 가입 한도 표시
- 은행에 확인할 질문 복사, 예적금 만기일 일정 파일 내려받기
- GenRank API v2에서 추출한 실제 주장과 측정 주·AI 모델 출처 표시
- 상품과 금액별 고유 주소 (예: `/deposit/busan-special/10000000`)
- 금리 두 개를 직접 넣는 계산기 (`/calc`)
- 사이트맵, 페이지별 공유 정보

### 화면 (실제 웹 템플릿, 테스트용 예시 데이터)

| 데스크톱 (1280px) | 모바일 (390px) |
| --- | --- |
| ![데스크톱 화면](design/captures/implementation-desktop.png) | ![모바일 화면](design/captures/implementation-mobile.png) |

지폐의 금색을 중심으로 따뜻한 종이색, 진한 회녹색 텍스트와 가로로 펼쳐지는 지폐를 사용합니다. 본문은 대비가 충분한 진한 색으로 표시하고, 키보드 및 동작 줄이기 설정을 지원합니다.

## 만들 것

- 등록된 상품 코드 목록 확대 및 모호한 복수 금리의 정교한 추출
- 서버리스 인스턴스 간 영속 캐시(Postgres), 주간 실행 스케줄 및 dbt 데이터 모델

## 실행

[uv](https://docs.astral.sh/uv/)가 필요합니다.

```sh
uv sync
# .env.example을 .env로 복사한 뒤 GENRANK_API_KEY와 FSS_API_KEY를 채운다
uv run --env-file .env uvicorn web.app:app --reload
uv run pytest
```

금융감독원 인증키는 [금융상품한눈에](https://finlife.fss.or.kr/finlife/api/finlifeApiKey/list.do?menuNo=700034)에서 받습니다. 키가 없어도 실행되지만 공시 금리 대신 안내 문구가 나옵니다.

### GenRank API

- 요청: `GET https://www.genrank.com/api/v2/questions/results`
- 쿼리: `slugs=financial-banks-transactional-general,financial-loans-transactional-general-2&language=ko`
- 인증: 서버 환경 변수 `GENRANK_API_KEY`를 Bearer 토큰으로 사용합니다.
- 응답에서 알려진 상품명과 단일 금리가 같은 행에 있는 주장을 추출합니다. 모호한 복수 금리, 금리 범위 등은 추정하지 않고 제외합니다. 같은 주장의 모델이 여러 개면 함께 표시하며, 서로 다른 주장 중 동률인 경우 해당 상품은 제외합니다.
- 같은 측정 주의 스냅샷을 재사용하고 월요일(KST)부터 새 주의 응답을 확인합니다. 새 측정 주가 없으면 6시간 뒤 갱신 확인, 요청 실패 시 15분 뒤 재시도합니다. 별도 수집은 `uv run --env-file .env python -m pipeline.collect`로 실행할 수 있습니다.
- 스냅샷에는 상품 식별자, 금리, 금리 종류, 모델명과 측정 주만 저장합니다. GenRank 원문은 저장하거나 공개하지 않습니다.
- API 실패 시 이전 스냅샷을 갱신 전 기록으로 표시합니다. 스냅샷까지 없으면 `web/claims.py`에 있는 2026-12-20 주 수동 확인 기록을 명시적으로 보여 줍니다.
- 로컬에서는 `data/genrank-claims.json`에 저장합니다. Vercel 임시 파일과 메모리 캐시는 서버리스 인스턴스가 사라지면 없어질 수 있으며, 인스턴스 간 영속 캐시는 아직 구성하지 않았습니다.

## 구조

| 폴더 | 역할 |
|---|---|
| `web/` | FastAPI 웹 화면, 금융감독원 공시 조회, GenRank 주장 추출, 이자 계산 |
| `pipeline/` | 구조화 주장 스냅샷 갱신 명령 |
| `dbt/` | 데이터 모델 (구현 전) |
| `tests/` | 테스트 |

## 데이터와 한계

- AI 답변 출처: GenRank.com ([예적금](https://www.genrank.com/ko-kr/q/financial-banks-transactional-general), [전세대출](https://www.genrank.com/ko-kr/q/financial-loans-transactional-general-2))
- 공시 금리는 "금융상품통합비교공시시스템(금융감독원) 금융회사 상품정보"를 사용합니다. 약관에 따라 저장하지 않고 화면을 열 때마다 조회합니다.
- 전세대출은 AI가 말한 금리와 공시 평균금리의 시점, 집계 기준이 다를 수 있습니다.
- 공시 우대조건별 금리 증분을 확정할 수 없는 경우에는 조건별 금리를 임의로 더하지 않고 기본금리와 최고금리 두 가지 경우를 비교합니다.
- 큰 이자 금액에서는 지폐 하나의 그림이 오만 원권 여러 장을 묶은 단위를 나타내며 실제 장수와 잔액을 표시합니다.
- 실제 금리는 개인 조건에 따라 다릅니다. 이 서비스는 금융 상품을 추천하거나 중개하지 않습니다.

## 사용한 AI 도구

기획과 코드 작성에 Claude Code를 사용했습니다.
