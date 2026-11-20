"""Write scrape artifacts safely inside a run directory."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def _flatten(value: Any) -> Any:
    if isinstance(value, (list, tuple)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return value


def write_records(
    run_dir: Path,
    records: list[dict[str, Any]],
    *,
    formats: list[str] | None = None,
    basename: str = "results",
    meta: dict[str, Any] | None = None,
) -> dict[str, str]:
    run_dir = Path(run_dir).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    base = _SAFE_NAME.sub("-", (basename or "results").strip()) or "results"
    wanted = [fmt.lower().strip() for fmt in (formats or ["csv", "json", "jsonl"]) if fmt]
    artifacts: dict[str, str] = {}

    if records:
        columns: list[str] = []
        for record in records:
            for key in record:
                if key not in columns:
                    columns.append(key)
    else:
        columns = []

    if "csv" in wanted:
        path = run_dir / f"{base}.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns or ["result"], extrasaction="ignore")
            writer.writeheader()
            if records:
                for record in records:
                    writer.writerow({key: _flatten(record.get(key, "")) for key in columns})
            else:
                writer.writerow({"result": ""})
        artifacts["csv"] = str(path)

    if "json" in wanted:
        path = run_dir / f"{base}.json"
        payload = {"meta": meta or {}, "count": len(records), "records": records}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        artifacts["json"] = str(path)

    if "jsonl" in wanted:
        path = run_dir / f"{base}.jsonl"
        with path.open("w", encoding="utf-8") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        artifacts["jsonl"] = str(path)

    if "md" in wanted or "markdown" in wanted:
        path = run_dir / f"{base}.md"
        lines = [f"# {meta.get('title') or 'Scrape results'}", ""]
        if meta:
            lines.append(f"- URL: {meta.get('url', '')}")
            lines.append(f"- Records: {len(records)}")
            lines.append("")
        if columns:
            lines.append("| " + " | ".join(columns) + " |")
            lines.append("| " + " | ".join("---" for _ in columns) + " |")
            for record in records[:500]:
                cells = [str(_flatten(record.get(key, ""))).replace("|", "\\|").replace("\n", " ") for key in columns]
                lines.append("| " + " | ".join(cells) + " |")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        artifacts["markdown"] = str(path)

    return artifacts


def write_json(path: Path, payload: Any) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return str(path)
