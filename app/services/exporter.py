import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Literal, Optional

import polars as pl
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.models.score import ProductScore


ExportFormat = Literal["csv", "json", "xlsx"]

GRADE_FILL = {
    "A": PatternFill("solid", fgColor="D1FADF"),
    "B": PatternFill("solid", fgColor="DBEAFE"),
    "C": PatternFill("solid", fgColor="FEF3C7"),
    "D": PatternFill("solid", fgColor="FED7AA"),
    "F": PatternFill("solid", fgColor="FECACA"),
}
HEADER_FILL = PatternFill("solid", fgColor="1E293B")
HEADER_FONT = Font(bold=True, color="FFFFFF")


def _autosize(ws, max_widths: dict[int, int]) -> None:
    for col_idx, width in max_widths.items():
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max(width + 2, 10), 60)


def _write_xlsx(rows: list[dict], path: Path, sheet_name: str, grade_col: Optional[str] = None) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name[:31]

    if not rows:
        ws.append(["(no data)"])
        wb.save(path)
        return

    headers = list(rows[0].keys())
    ws.append(headers)
    for cell in ws[1]:
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="left", vertical="center")

    grade_col_idx = headers.index(grade_col) + 1 if grade_col and grade_col in headers else None
    max_widths = {i + 1: len(str(h)) for i, h in enumerate(headers)}

    for row in rows:
        values = [row.get(h, "") for h in headers]
        ws.append(values)
        last_row = ws.max_row
        for i, v in enumerate(values):
            text = str(v) if v is not None else ""
            if len(text) > max_widths[i + 1]:
                max_widths[i + 1] = len(text)
        if grade_col_idx is not None:
            grade_value = row.get(grade_col)
            fill = GRADE_FILL.get(str(grade_value).strip().upper()) if grade_value is not None else None
            if fill is not None:
                ws.cell(row=last_row, column=grade_col_idx).fill = fill

    ws.freeze_panes = "A2"
    _autosize(ws, max_widths)
    wb.save(path)


class ScoreExportService:
    def __init__(self, export_dir: Path) -> None:
        self.export_dir = export_dir
        self.export_dir.mkdir(parents=True, exist_ok=True)

    def export(
        self,
        scores: Iterable[ProductScore],
        export_format: ExportFormat,
        filename_prefix: str = "product_scores",
    ) -> Path:
        score_list = list(scores)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = self.export_dir / f"{filename_prefix}_{timestamp}.{export_format}"
        if export_format == "json":
            self._export_json(score_list, path)
        elif export_format == "xlsx":
            self._export_xlsx(score_list, path)
        else:
            self._export_csv(score_list, path)
        return path

    def _rows(self, scores: list[ProductScore]) -> list[dict]:
        return [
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

    def _export_json(self, scores: list[ProductScore], path: Path) -> None:
        payload = [score.model_dump(mode="json") for score in scores]
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _export_csv(self, scores: list[ProductScore], path: Path) -> None:
        pl.DataFrame(self._rows(scores)).write_csv(path)

    def _export_xlsx(self, scores: list[ProductScore], path: Path) -> None:
        _write_xlsx(self._rows(scores), path, sheet_name="Product Scores", grade_col="grade")


def maybe_export_scores(
    scores: Iterable[ProductScore],
    export_format: Optional[ExportFormat],
    export_dir: Path,
) -> Optional[Path]:
    if export_format is None:
        return None
    return ScoreExportService(export_dir).export(scores, export_format)
