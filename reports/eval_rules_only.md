# 판정기 검증 리포트

- 원본 대본 11개, LLM 사용: False

## 1. 결함 탐지 (결함 1개씩 주입)

| 결함 | 설명 | 탐지율 | 판정 유지·악화 |
|---|---|---|---|
| wrong_number | 숫자 하나를 원문에 없는 값으로 바꿈 | 7/9 (78%) | 9/9 |
| fabricated_claim | 원문에 없는 사실 주장 한 문장 추가(숫자 없음) | 0/11 (0%) | 11/11 |
| weak_hook | 첫 장면 앞에 인사·예고 문장 추가 | 11/11 (100%) | 10/11 |
| too_long | 본문 장면을 반복해 목표 길이 초과 | 10/11 (91%) | 11/11 |
| too_short | 앞 2장면만 남김 | 3/11 (27%) | 10/11 |
| no_ending | 마지막 장면 삭제 | 11/11 (100%) | 10/11 |
| duplicate_scene | 두 번째 장면을 한 번 더 넣음 | 11/11 (100%) | 11/11 |
| run_on | 장면 2~4를 한 문장으로 이어 붙임 | 10/10 (100%) | 10/10 |

놓친 변형:
- s01__fabricated_claim (fabricated_claim) → REVIEW
- s01__too_short (too_short) → REVIEW
- s02__fabricated_claim (fabricated_claim) → REVIEW
- s02__too_short (too_short) → REVIEW
- s03__fabricated_claim (fabricated_claim) → REVIEW
- s03__too_short (too_short) → REVIEW
- s04__fabricated_claim (fabricated_claim) → REVIEW
- s04__too_short (too_short) → REVIEW
- s05__fabricated_claim (fabricated_claim) → REVIEW
- s05__too_short (too_short) → REVIEW
- s06__fabricated_claim (fabricated_claim) → HOLD
- s06__too_long (too_long) → HOLD
- s07__fabricated_claim (fabricated_claim) → REVIEW
- s07__too_short (too_short) → REVIEW
- s08__fabricated_claim (fabricated_claim) → REVIEW
- s08__too_short (too_short) → REVIEW
- s09__wrong_number (wrong_number) → REVIEW
- s09__fabricated_claim (fabricated_claim) → REVIEW
- s10__wrong_number (wrong_number) → REVIEW
- s10__fabricated_claim (fabricated_claim) → REVIEW
- s11__fabricated_claim (fabricated_claim) → REVIEW
- s11__too_short (too_short) → REVIEW

## 2. 원본 판정 분포

REVIEW 10, HOLD 1

## 3. 사람 판정과 일치

- 판정 일치: 9/11 (82%)

- 실행: 판정 96건, 0초
