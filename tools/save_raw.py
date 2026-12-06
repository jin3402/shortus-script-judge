"""쇼더스 페이지가 받은 대본 응답(JSON)을 data/raw/{sid}.json 으로 저장한다.

사용: python tools/save_raw.py s02 data/inputs/in02_community.txt community "의도" JOB_ID < script.json
텍스트 입력은 원문 = 입력 파일이다(쇼더스 text-source body와 같은지 s01에서 확인).
링크 입력은 --source-json 으로 text-source 응답을 따로 넣는다.
"""
import json, sys, pathlib
sid, input_file, input_type, intent, job_id = sys.argv[1:6]
script = json.loads(sys.stdin.read())
src_path = pathlib.Path(input_file)
body = src_path.read_text(encoding="utf-8").strip() if src_path.suffix == ".txt" else json.loads(src_path.read_text(encoding="utf-8"))["body"]
out = {"input_file": str(src_path.relative_to("data")), "input_type": input_type, "intent": intent,
       "job": {"job_id": job_id, "start_params": {"target_sec": 35, "script_mode": "rewrite", "hook_intensity": "medium"}},
       "script": script, "text_source": {"id": script.get("text_source_id"), "body": body}}
p = pathlib.Path("data/raw") / f"{sid}.json"
p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print("saved", p, "sections", len(script["sections"]), "narration_sec", round(script["narration_sec"], 1))
