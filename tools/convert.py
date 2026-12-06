"""data/raw/sNN.json(쇼더스 응답 원본) → data/scripts/sNN.json(판정기 입력)."""
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from judge.schema import Script

out = pathlib.Path("data/scripts"); out.mkdir(parents=True, exist_ok=True)
for p in sorted(pathlib.Path("data/raw").glob("s*.json")):
    raw = json.loads(p.read_text(encoding="utf-8"))
    s = Script.from_shortus(raw, p.stem)
    (out / p.name).write_text(json.dumps(s.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
    print(p.stem, len(s.scenes), s.meta["narration_sec"])
