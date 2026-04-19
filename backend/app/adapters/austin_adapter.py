from __future__ import annotations

from pathlib import Path

from backend.app.adapters.base import AdapterPlan, NormalizedProfile
from backend.app.adapters.pyspy_adapter import PySpyAdapter


class AustinAdapter:
    name = "austin"
    supports_attach = True

    def build_plan(self, *, pid: int, output_dir: Path, duration_seconds: int | None = None) -> AdapterPlan:
        output = output_dir / "artifacts" / "austin" / "profile.mojo"
        command = ["austin", "-o", str(output), "-p", str(pid)]
        return AdapterPlan(
            name=self.name,
            command=command,
            output_path=output,
            notes="Austin raw capture. 완료 후 austin2speedscope로 Speedscope JSON으로 변환해 ingest한다.",
        )

    def parse(self, artifact_path: Path, *, run_id: str) -> NormalizedProfile:
        parsed = PySpyAdapter().parse(artifact_path, run_id=run_id)
        parsed.profiler_name = self.name
        parsed.raw_metadata = {**parsed.raw_metadata, "source_profiler": self.name}
        for issue in parsed.issues:
            if isinstance(issue, dict):
                summary = issue.get("summary")
                if isinstance(summary, str):
                    issue["summary"] = summary.replace("py-spy", "Austin")
                evidence = issue.get("evidence")
                if isinstance(evidence, dict):
                    evidence.setdefault("source_profiler", self.name)
        return parsed
