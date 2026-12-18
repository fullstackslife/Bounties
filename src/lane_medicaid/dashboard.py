"""Local FastAPI dashboard for a completed BADGE run."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from src.lane_medicaid.packet import build_case_dict, render_case_md
from src.lane_medicaid.report import build_run_summary
from src.common.db import connect


def create_app(run_dir: Path | str, llm_mode: Optional[bool] = None) -> FastAPI:
    run_dir = Path(run_dir)
    db_path = run_dir / "badge.db"
    cases_dir = run_dir / "cases"
    static_dir = Path(__file__).resolve().parents[2] / "static"

    meta_path = run_dir / "summary.json"
    if llm_mode is None:
        if meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            llm_mode = meta.get("mode") == "llm"
        else:
            llm_mode = False

    app = FastAPI(title="BADGE Hunter Dashboard", docs_url=None, redoc_url=None)

    @app.get("/", response_class=HTMLResponse)
    def index():
        html = (static_dir / "dashboard.html").read_text(encoding="utf-8")
        return HTMLResponse(html)

    @app.get("/api/summary")
    def api_summary():
        if not db_path.exists():
            raise HTTPException(404, "No badge.db in run directory")
        return build_run_summary(db_path, llm_mode=bool(llm_mode))

    @app.get("/api/case/{npi}")
    def api_case(npi: str):
        # Prefer written packet if present.
        if cases_dir.exists():
            for folder in cases_dir.iterdir():
                if folder.is_dir() and folder.name.startswith(f"{npi}_"):
                    md = folder / "case.md"
                    js = folder / "case.json"
                    return {
                        "npi": npi,
                        "markdown": md.read_text(encoding="utf-8") if md.exists() else None,
                        "json": json.loads(js.read_text(encoding="utf-8")) if js.exists() else None,
                        "path": str(folder),
                    }
        if not db_path.exists():
            raise HTTPException(404, "Case not found")
        conn = connect(db_path)
        try:
            case = build_case_dict(conn, npi)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        finally:
            conn.close()
        return {"npi": npi, "markdown": render_case_md(case), "json": case}

    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    return app


def serve(run_dir: Path | str, host: str = "127.0.0.1", port: int = 8000) -> None:
    import uvicorn

    app = create_app(run_dir)
    uvicorn.run(app, host=host, port=port)
