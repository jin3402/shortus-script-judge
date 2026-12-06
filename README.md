# 쇼더스 대본 품질 판정기

쇼더스(ShortUs)가 만든 장면별 대본을 **렌더링 전에** 보고 **통과 / 검토 / 보류**를 정한다.
판정마다 점수(1~5)와 항목별 진단을 낸다. 진단에는 대본에서 그대로 인용한 근거와 고칠 방향이 붙는다.

| 문서 | 내용 |
|---|---|
| [docs/설계설명.md](docs/설계설명.md) | 좋은 대본의 기준 → 판정 방식 → 검증 방법과 결과 (제출 문서) |
| [SPEC.md](SPEC.md) | 함정 목록, 판정 계약(입출력), 범위, AI의 역할, 검증 기준 |
| [DECISIONS.md](DECISIONS.md) | 시간순 결정 기록. 뒤집은 결정과 사용 시간 포함 |
| [reports/eval_report_local.md](reports/eval_report_local.md) | 검증 결과 원자료: 로컬 LLM 포함 · [규칙만](reports/eval_rules_only.md) · [로컬 1차(수정 전)](reports/eval_report_local_v1.md) |

## 실행

Python 3.10 이상이 필요하다. 규칙 판정은 표준 라이브러리만 쓴다. LLM 판정을 쓸 때만 `anthropic` SDK를 설치한다.

```bash
# 규칙만으로 판정 (설치 없이 바로)
python3 -m judge data/scripts/s01.json --no-llm

# LLM 판정 포함 (기본 모델 claude-opus-5-5)
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
export ANTHROPIC_API_KEY=...          # 키는 환경변수로만. 파일에 넣지 않는다
.venv/bin/python -m judge data/scripts/s01.json
# 선택: JUDGE_MODEL=claude-sonnet-5-5 (비용↓), JUDGE_EFFORT=low|medium|high

# 로컬 LLM으로 판정 (크레딧 없이, Ollama)
brew install ollama && ollama serve &      # 한 번만
ollama pull qwen2.5:7b                     # 약 4.7GB
JUDGE_BACKEND=ollama python3 -m judge data/scripts/s01.json

# 검증: 결함 주입 82개 + 라벨 일치 + 3회 반복 안정성
.venv/bin/python -m eval.run_eval data/scripts/*.json --repeat 3
python3 -m eval.run_eval data/scripts/*.json --no-llm --out reports/eval_rules_only.md   # 규칙만
JUDGE_BACKEND=ollama python3 -m eval.run_eval data/scripts/*.json \
  --mutations fabricated_claim,wrong_number,weak_hook,no_ending --repeat 2 --workers 2 \
  --out reports/eval_report_local.md                                                    # 로컬 LLM (약 30분)

# 단위 테스트
python3 -m unittest discover -s tests -t .
```

## 쇼더스 대본을 더 모으려면

1. 쇼더스에서 **자동 제작을 끄고** 원문을 넣으면 대본 단계에서 멈춘다. 대본까지는 크레딧이 들지 않는다.
2. 대본 화면의 응답(`/v1/t2s/scripts/{id}`)을 JSON으로 저장해서 원본으로 남긴다.
   ```bash
   python3 tools/save_raw.py s12 data/inputs/in12_xxx.txt blog "입력 의도" JOB_ID < script.json
   ```
3. 판정기 입력으로 변환한다: `python3 tools/convert.py` (`data/raw/s*.json` → `data/scripts/s*.json`)

## 출력 예 (실제 실행, s01)

```
## s01 — 검토 (점수 2.25, llm+rules)
- 예상 길이 25.4초 · 장면 5개
- 항목별 점수
  - core_message: 2 — "메뉴를 22개에서 9개로 줄이자 재료 폐기가 절반이 됐습니다."
    → 글쓴이의 당부인 '메뉴는 적을수록 좋다…'를 글쓴이의 말로 인용해 대본에 넣는다.
  - ending: 2 — "지난달에는 처음으로 월 순이익 380만 원을 내게 됐어요." → 당부로 정리하거나 질문으로 마무리
  ...
- 규칙 경고
  - [duration] 예상 길이 25.4초로 목표(30~45초)보다 짧음 → 원문 내용(빠진 결론·사례)을 보강해 재생성 권장
  - [roles] cta 섹션인데 행동 유도·질문·정리가 없고 사실 진술임 (장면 4)
  - [takeaway] 원문의 결론·질문·당부가 대본에 없음(겹침 0%)
```

## 구조

```
judge/   schema.py(입력·쇼더스 변환) · rules.py(규칙 9종) · llm.py(LLM 판정+근거 검증, Claude/Ollama)
         grounding.py(문장 단위 근거 확인) · verdict.py(최종 판정)
eval/    mutate.py(결함 주입 8종) · run_eval.py(검증 리포트)
tools/   save_raw.py(쇼더스 응답 저장) · convert.py(판정기 입력으로 변환)
data/    inputs/(쇼더스에 넣은 원문) · raw/(쇼더스 응답 원본) · scripts/(판정기 입력) · labels/(참고 라벨)
tests/   단위 테스트, 손으로 쓴 예시 대본(검증 수치에는 넣지 않음)
```

뉴스 기사 2건(s09, s10)은 기사 본문 저작권 때문에 저장소에 원문을 올리지 않았다. 검증 결과에는 포함돼 있다.
