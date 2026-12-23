# pipeline

GenRank API v2에서 금융 질문의 답변을 받아 상품·금리·모델·측정 주만 구조화해 스냅샷으로 저장합니다.

```sh
uv run --env-file .env python -m pipeline.collect
```

- 선택 목록 파일(`web/catalog.json`)은 `python -m pipeline.catalog`로 만듭니다. 설명은 루트 README에 있습니다.
- 웹 서버도 새 측정 주에 자동으로 확인합니다. 같은 주에는 기존 API 스냅샷을 사용합니다.
- 저장 위치는 기본 `data/genrank-claims.json`(Git 제외)입니다. `GENRANK_SNAPSHOT_PATH`로 변경할 수 있습니다.
- 원본 답변과 금융감독원 공시 데이터는 저장하지 않습니다.
- 월요일(KST) 스케줄을 권장합니다. 별도 스케줄러나 Postgres는 아직 연결하지 않았습니다.
