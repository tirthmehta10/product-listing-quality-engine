import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Literal, Optional

import polars as pl

from app.models.score import ProductScore


class ScoreExportService:
    def __init__(self, export_dir: Path) -> None:
        self.export_dir = export_dir
        self.export_dir.mkdir(parents=True, exist_ok=True)

    def export(
        self,
        scores: Iterable[ProductScore],
        export_format: Literal["csv", "json"],
        filename_prefix: str = "product_scores",
    ) -> Path:
        score_list = list(scores)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = self.export_dir / f"{filename_prefix}_{timestamp}.{export_format}"
        if export_format == "json":
            self._export_json(score_list, path)
        else:
            self._export_csv(score_list, path)
        return path

    def _export_json(self, scores: list[ProductScore], path: Path) -> None:
        payload = [score.model_dump(mode="json") for score in scores]
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _export_csv(self, scores: list[ProductScore], path: Path) -> None:
        rows = [
            {
                "product_id": score.product_id,
                "score": score.score,
                "raw_score": score.raw_score,
                "grade": score.grade,
                "deduction_total": score.deduction_total,
                "issue_count": len(score.issues),
                "critical_issue_count": sum(1 for i in score.issues if i.severity == "critical"),
                "major_issue_count": sum(1 for i in score.issues if i.severity == "major"),
                "priority_score": score.priority_score,
                "impact_level": score.impact_level,
                "hard_fail_flags": ",".join(score.hard_fail_flags),
                "issues": "; ".join(issue.rule_id for issue in score.issues),
                "evaluated_at": score.evaluated_at.isoformat(),
            }
            for score in scores
        ]
        pl.DataFrame(rows).write_csv(path)


def maybe_export_scores(
    scores: Iterable[ProductScore],
    export_format: Optional[Literal["csv", "json"]],
    export_dir: Path,
) -> Optional[Path]:
    if export_format is None:
        return None
    return ScoreExportService(export_dir).export(scores, export_format)

