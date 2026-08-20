from __future__ import annotations

from dataclasses import asdict

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import WEB_DIR, WEB_OUTPUT_DIR, WEB_PORT
from .h3_workflow import RESOLUTION_PRESETS
from .jobs import JobManager

WEB_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="MiniMax H3 Local Web")
jobs = JobManager()

app.mount("/assets", StaticFiles(directory=str(WEB_DIR)), name="assets")
app.mount("/outputs", StaticFiles(directory=str(WEB_OUTPUT_DIR)), name="outputs")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/config")
def config() -> dict:
    return {
        "resolutions": list(RESOLUTION_PRESETS.keys()),
        "defaults": {
            "resolution": "0.2MP 16:9 - 608x352",
            "duration": 2,
            "steps": 12,
        },
    }


@app.get("/api/status")
def status() -> dict:
    return jobs.status_summary()


@app.post("/api/generate")
def generate(payload: dict) -> dict:
    try:
        job = jobs.create(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return asdict(job)


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    data = asdict(job)
    if data.get("error"):
        data["error"] = data["error"].splitlines()[0]
    return data


def main() -> None:
    import uvicorn

    uvicorn.run("app.server:app", host="127.0.0.1", port=WEB_PORT, reload=False)


if __name__ == "__main__":
    main()
