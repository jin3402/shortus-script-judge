"""대본 입력 형식.

쇼더스가 내보내는 대본을 아래 형태로 바꿔서 판정기에 넣는다.
쇼더스 원본 형식이 확인되면 adapters.py 에서 변환한다.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Scene:
    index: int
    narration: str            # 내레이션(TTS로 읽히는 문장)
    caption: str = ""         # 화면 자막(내레이션과 다를 때만)
    visual: str = ""          # 장면 화면 설명·이미지 프롬프트가 있으면
    duration_sec: float | None = None  # 쇼더스가 장면 길이를 주면 사용
    role: str = ""            # 쇼더스 섹션 역할: hook / point / stat / quote / cta


@dataclass
class Script:
    script_id: str
    source_text: str                      # 사용자가 넣은 원문(기사·블로그 등)
    scenes: list[Scene]
    title: str = ""
    target_min_sec: float = 30.0
    target_max_sec: float = 45.0
    meta: dict = field(default_factory=dict)

    @property
    def full_narration(self) -> str:
        return " ".join(s.narration.strip() for s in self.scenes if s.narration.strip())

    @classmethod
    def from_dict(cls, d: dict) -> "Script":
        scenes = [
            Scene(
                index=s.get("index", i),
                narration=s.get("narration", ""),
                caption=s.get("caption", ""),
                visual=s.get("visual", ""),
                duration_sec=s.get("duration_sec"),
                role=s.get("role", ""),
            )
            for i, s in enumerate(d["scenes"])
        ]
        return cls(
            script_id=d["script_id"],
            source_text=d.get("source_text", ""),
            scenes=scenes,
            title=d.get("title", ""),
            target_min_sec=d.get("target_min_sec", 30.0),
            target_max_sec=d.get("target_max_sec", 45.0),
            meta=d.get("meta", {}),
        )

    @classmethod
    def from_shortus(cls, raw: dict, script_id: str) -> "Script":
        """쇼더스 대본 응답(`/v1/t2s/scripts/{id}`) + 원문을 판정기 입력으로 바꾼다 (D-19).

        섹션 길이(estimated_sec)는 쇼더스 추정치라 meta에만 두고, 장면 길이는 판정기가 따로 계산한다.
        전체 나레이션 길이(narration_sec, TTS 1.1배속 기준)는 길이 판정에 우선 사용한다.
        """
        sc = raw["script"]
        scenes = [Scene(index=i, narration=x["text"], role=x.get("role", "")) for i, x in enumerate(sc["sections"])]
        ungrounded = [{"section": i, "numbers": x.get("ungrounded_numbers", []), "facts": x.get("ungrounded_facts", [])}
                      for i, x in enumerate(sc["sections"]) if x.get("ungrounded_numbers") or x.get("ungrounded_facts")]
        return cls(
            script_id=script_id,
            source_text=raw["text_source"]["body"],
            scenes=scenes,
            title=raw.get("title", ""),
            target_min_sec=30.0,
            target_max_sec=45.0,
            meta={
                "source": "shortus",
                "input_type": raw.get("input_type"),
                "intent": raw.get("intent"),
                "requested_target_sec": raw["job"]["start_params"].get("target_sec"),
                "narration_sec": round(sc.get("narration_sec") or 0, 2),
                "shortus_estimated_duration_sec": sc.get("estimated_duration_sec"),
                "shortus_section_sec": [x.get("estimated_sec") for x in sc["sections"]],
                "shortus_ungrounded": ungrounded,
            },
        )

    @classmethod
    def load(cls, path: str | Path) -> "Script":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def to_dict(self) -> dict:
        return {
            "script_id": self.script_id,
            "title": self.title,
            "source_text": self.source_text,
            "target_min_sec": self.target_min_sec,
            "target_max_sec": self.target_max_sec,
            "meta": self.meta,
            "scenes": [
                {
                    "index": s.index,
                    "narration": s.narration,
                    "caption": s.caption,
                    "visual": s.visual,
                    "duration_sec": s.duration_sec,
                    "role": s.role,
                }
                for s in self.scenes
            ],
        }
