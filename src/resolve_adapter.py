"""Timeline exporter adapters. FCPXML is the default; Studio is a stub."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from src.fcpxml_exporter import export_fcpxml
from src.marker_edl import export_marker_edl
from src.timeline import EditPlan, ResolvedTimeline


class TimelineExporter(Protocol):
    name: str

    def export(self, timeline: ResolvedTimeline, output_dir: Path, job_slug: str) -> dict[str, Path]:
        ...


class FcpxmlExporter:
    name = "fcpxml"

    def export(self, timeline: ResolvedTimeline, output_dir: Path, job_slug: str) -> dict[str, Path]:
        output_dir.mkdir(parents=True, exist_ok=True)
        plan_path = output_dir / "edit_plan.json"
        plan = (
            EditPlan.model_validate_json(plan_path.read_text(encoding="utf-8"))
            if plan_path.exists()
            else None
        )
        fcpxml = export_fcpxml(timeline, output_dir / f"{job_slug}.fcpxml", job_slug, plan=plan)
        markers = export_marker_edl(timeline, output_dir / f"{job_slug}_markers.edl", job_slug)
        return {"fcpxml": fcpxml, "markers": markers}


class ResolveStudioExporter:
    name = "studio"

    def export(self, timeline: ResolvedTimeline, output_dir: Path, job_slug: str) -> dict[str, Path]:
        raise NotImplementedError(
            "ResolveStudioExporter is a stub. Set RESOLVE_ADAPTER=fcpxml, or implement "
            "the Studio scripting bridge in src/resolve_adapter.py."
        )


def get_exporter(adapter_name: str) -> TimelineExporter:
    normalized = (adapter_name or "fcpxml").strip().lower()
    if normalized in {"fcpxml", "free", "default"}:
        return FcpxmlExporter()
    if normalized in {"studio", "resolve", "resolve_studio"}:
        return ResolveStudioExporter()
    raise ValueError(f"Unknown RESOLVE_ADAPTER '{adapter_name}'. Use fcpxml or studio.")
