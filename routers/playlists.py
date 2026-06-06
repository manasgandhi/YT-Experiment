import json
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel

from database import get_db
from services.youtube import get_user_playlists, run_merge

router = APIRouter()

# Single shared executor so background merges don't spawn unlimited threads
_executor = ThreadPoolExecutor(max_workers=4)


def _require_user(request: Request) -> str:
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user_id


class MergeRequest(BaseModel):
    playlist_ids: list[str]
    new_title: str
    description: str = ""


@router.get("/playlists")
async def list_playlists(request: Request):
    user_id = _require_user(request)
    try:
        playlists = get_user_playlists(user_id)
        return {"playlists": playlists}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/merge")
async def start_merge(request: Request, body: MergeRequest):
    user_id = _require_user(request)

    if len(body.playlist_ids) < 2:
        raise HTTPException(status_code=400, detail="Select at least 2 playlists to merge.")
    if not body.new_title.strip():
        raise HTTPException(status_code=400, detail="Provide a name for the new playlist.")

    job_id = str(uuid.uuid4())

    with get_db() as conn:
        conn.execute(
            "INSERT INTO merge_jobs (job_id, user_id, status) VALUES (?, ?, 'pending')",
            (job_id, user_id),
        )
        conn.commit()

    # Run the merge in a thread so it doesn't block the event loop
    _executor.submit(
        run_merge,
        job_id,
        user_id,
        body.playlist_ids,
        body.new_title.strip(),
        body.description.strip(),
    )

    return {"job_id": job_id}


@router.get("/merge/{job_id}/status")
async def merge_status(job_id: str, request: Request):
    user_id = _require_user(request)

    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM merge_jobs WHERE job_id = ? AND user_id = ?",
            (job_id, user_id),
        ).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Job not found")

    return {
        "status": row["status"],
        "progress": row["progress"],
        "total": row["total"],
        "result": json.loads(row["result"]) if row["result"] else None,
        "error": row["error"],
    }
