# 판정기 검증 리포트

- 원본 대본 11개, LLM 사용: True

## 1. 결함 탐지 (결함 1개씩 주입)

| 결함 | 설명 | 탐지율 | 판정 유지·악화 |
|---|---|---|---|
| wrong_number | 숫자 하나를 원문에 없는 값으로 바꿈 | 8/9 (89%) | 9/9 |
| fabricated_claim | 원문에 없는 사실 주장 한 문장 추가(숫자 없음) | 6/11 (55%) | 11/11 |
| weak_hook | 첫 장면 앞에 인사·예고 문장 추가 | 11/11 (100%) | 10/11 |
| no_ending | 마지막 장면 삭제 | 11/11 (100%) | 10/11 |

놓친 변형:
- s01__fabricated_claim (fabricated_claim) → REVIEW
- s02__fabricated_claim (fabricated_claim) → REVIEW
- s03__fabricated_claim (fabricated_claim) → REVIEW
- s10__wrong_number (wrong_number) → REVIEW
- s10__fabricated_claim (fabricated_claim) → REVIEW
- s11__fabricated_claim (fabricated_claim) → HOLD

## 2. 원본 판정 분포

REVIEW 9, HOLD 2

## 3. 사람 판정과 일치

- 판정 일치: 8/11 (73%)
- hook 점수 순위상관(Spearman): -0.29 (n=8)
- clarity 점수 순위상관(Spearman): 0.57 (n=8)
- visual_fit 점수 순위상관(Spearman): 0.39 (n=7)
- spoken_style 점수 순위상관(Spearman): 0.43 (n=7)
- ending 점수 순위상관(Spearman): 0.50 (n=5)

## 4. 안정성

- 2회 반복 시 판정이 바뀐 대본: 0/11 (0%)
- 같은 대본 점수 최대-최소 차: 평균 0.02, 최대 0.20

- 실행: 판정 64건, 1803초
- LLM 판정 성공 64/64건
