import os
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from database import get_db
from datetime import datetime


YOUTUBE_SCOPES = ["https://www.googleapis.com/auth/youtube"]


def get_credentials(user_id: str) -> Credentials:
    with get_db() as conn:
        user = conn.execute(
            "SELECT access_token, refresh_token, token_expiry FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()

    if not user:
        raise ValueError("User not found")

    creds = Credentials(
        token=user["access_token"],
        refresh_token=user["refresh_token"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.getenv("GOOGLE_CLIENT_ID"),
        client_secret=os.getenv("GOOGLE_CLIENT_SECRET"),
        scopes=YOUTUBE_SCOPES,
    )

    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with get_db() as conn:
            conn.execute(
                "UPDATE users SET access_token = ?, token_expiry = ?, updated_at = ? WHERE id = ?",
                (
                    creds.token,
                    creds.expiry.isoformat() if creds.expiry else None,
                    datetime.now().isoformat(),
                    user_id,
                ),
            )
            conn.commit()

    return creds


def get_youtube_service(user_id: str):
    creds = get_credentials(user_id)
    return build("youtube", "v3", credentials=creds)


def get_user_playlists(user_id: str) -> list:
    youtube = get_youtube_service(user_id)
    playlists = []
    next_page_token = None

    while True:
        resp = (
            youtube.playlists()
            .list(
                part="snippet,contentDetails",
                mine=True,
                maxResults=50,
                pageToken=next_page_token,
            )
            .execute()
        )

        for item in resp.get("items", []):
            snippet = item["snippet"]
            thumbnails = snippet.get("thumbnails", {})
            thumb = (
                thumbnails.get("medium", thumbnails.get("default", {})).get("url", "")
            )
            playlists.append(
                {
                    "id": item["id"],
                    "title": snippet["title"],
                    "description": snippet.get("description", ""),
                    "thumbnail": thumb,
                    "itemCount": item["contentDetails"]["itemCount"],
                }
            )

        next_page_token = resp.get("nextPageToken")
        if not next_page_token:
            break

    return playlists


def get_playlist_items(user_id: str, playlist_id: str) -> list:
    youtube = get_youtube_service(user_id)
    items = []
    next_page_token = None

    while True:
        resp = (
            youtube.playlistItems()
            .list(
                part="snippet,contentDetails",
                playlistId=playlist_id,
                maxResults=50,
                pageToken=next_page_token,
            )
            .execute()
        )

        for item in resp.get("items", []):
            video_id = item["contentDetails"]["videoId"]
            snippet = item["snippet"]
            # Skip deleted/private videos that have no real videoId
            if video_id == "deleted video" or snippet.get("title") in (
                "Deleted video",
                "Private video",
            ):
                continue
            thumbnails = snippet.get("thumbnails", {})
            thumb = (
                thumbnails.get("medium", thumbnails.get("default", {})).get("url", "")
            )
            items.append(
                {
                    "videoId": video_id,
                    "title": snippet.get("title", ""),
                    "thumbnail": thumb,
                }
            )

        next_page_token = resp.get("nextPageToken")
        if not next_page_token:
            break

    return items


def create_playlist(user_id: str, title: str, description: str = "") -> str:
    youtube = get_youtube_service(user_id)
    resp = (
        youtube.playlists()
        .insert(
            part="snippet,status",
            body={
                "snippet": {"title": title, "description": description},
                "status": {"privacyStatus": "private"},
            },
        )
        .execute()
    )
    return resp["id"]


def add_video_to_playlist(user_id: str, playlist_id: str, video_id: str):
    youtube = get_youtube_service(user_id)
    youtube.playlistItems().insert(
        part="snippet",
        body={
            "snippet": {
                "playlistId": playlist_id,
                "resourceId": {"kind": "youtube#video", "videoId": video_id},
            }
        },
    ).execute()


def run_merge(
    job_id: str,
    user_id: str,
    playlist_ids: list,
    new_title: str,
    description: str,
):
    """Called from a background thread. Updates merge_jobs table as it progresses."""
    import json

    def update_job(status, progress, total, result=None, error=None):
        with get_db() as conn:
            conn.execute(
                """UPDATE merge_jobs
                   SET status=?, progress=?, total=?, result=?, error=?, updated_at=?
                   WHERE job_id=?""",
                (
                    status,
                    progress,
                    total,
                    json.dumps(result) if result else None,
                    error,
                    datetime.now().isoformat(),
                    job_id,
                ),
            )
            conn.commit()

    try:
        update_job("collecting", 0, 0)

        # Collect all unique videos in order
        all_videos = []
        seen_ids = set()

        for pid in playlist_ids:
            for video in get_playlist_items(user_id, pid):
                if video["videoId"] not in seen_ids:
                    seen_ids.add(video["videoId"])
                    all_videos.append(video)

        total = len(all_videos)
        if total == 0:
            update_job("failed", 0, 0, error="No videos found in the selected playlists.")
            return

        update_job("creating", 0, total)
        new_playlist_id = create_playlist(user_id, new_title, description)

        added = 0
        failed_videos = []

        for i, video in enumerate(all_videos):
            try:
                add_video_to_playlist(user_id, new_playlist_id, video["videoId"])
                added += 1
            except Exception:
                failed_videos.append(video["title"])
            update_job("adding", i + 1, total)

        result = {
            "playlistId": new_playlist_id,
            "url": f"https://www.youtube.com/playlist?list={new_playlist_id}",
            "totalUnique": total,
            "added": added,
            "failed": len(failed_videos),
        }
        update_job("completed", total, total, result=result)

    except Exception as exc:
        update_job("failed", 0, 0, error=str(exc))
