from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import json


@dataclass
class PipelineEvent:
    stage: str
    mode: str
    tool: str
    action: str
    status: str = "ok"
    inputs: dict[str, Any] = field(default_factory=dict)
    outputs: dict[str, Any] = field(default_factory=dict)
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class PipelineLogger:
    def __init__(self, work_dir: Path):
        self.work_dir = work_dir
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.events: list[PipelineEvent] = []
        self.jsonl_path = self.work_dir / "pipeline-log.jsonl"
        self.report_path = self.work_dir / "pipeline-report.md"
        self.jsonl_path.write_text("", encoding="utf-8")

    def log(
        self,
        stage: str,
        mode: str,
        tool: str,
        action: str,
        status: str = "ok",
        inputs: dict[str, Any] | None = None,
        outputs: dict[str, Any] | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        event = PipelineEvent(
            stage=stage,
            mode=mode,
            tool=tool,
            action=action,
            status=status,
            inputs=_copy_jsonable(inputs or {}),
            outputs=_copy_jsonable(outputs or {}),
            details=_copy_jsonable(details or {}),
        )
        self.events.append(event)
        with self.jsonl_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(asdict(event), ensure_ascii=False) + "\n")
        self.write_report()

    def write_report(self) -> None:
        lines = ["# Pipeline Report", ""]
        for event in self.events:
            lines.append(f"## {event.stage}")
            lines.append("")
            lines.append(f"- Mode: {event.mode}")
            lines.append(f"- Tool: {event.tool}")
            lines.append(f"- Action: {event.action}")
            lines.append(f"- Status: {event.status}")
            if event.inputs:
                lines.append(f"- Inputs: `{json.dumps(event.inputs, ensure_ascii=False)}`")
            if event.outputs:
                lines.append(f"- Outputs: `{json.dumps(event.outputs, ensure_ascii=False)}`")
            if event.details:
                lines.append(f"- Details: `{json.dumps(event.details, ensure_ascii=False)}`")
            lines.append("")
        self.report_path.write_text("\n".join(lines), encoding="utf-8")


def _copy_jsonable(value: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))
