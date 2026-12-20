"""Local FastAPI server serving frontend/ and global API routes on http://127.0.0.1:8000."""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.core import db
from backend.core.geo_provider import get_active_geo_provider, get_geo_provider_label
from backend.handlers.api import (
    HostAuthError,
    PlanNotFoundError,
    handle_add_participant,
    handle_add_suggestion,
    handle_create_or_update_plan,
    handle_delete_participant,
    handle_fairness,
    handle_get_alerts,
    handle_get_plan,
    handle_get_plans,
    handle_lock_plan,
    handle_manage_timings,
    handle_patch_plan,
    handle_report_traffic_delay,
    handle_reset_delays,
    handle_reverse_place,
    handle_search_places,
    handle_update_participant,
    handle_update_room_notes,
)
from backend.handlers.scheduled_check import run_scheduled_check

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"


def _raise_http_for_error(exc):
    """Map domain exceptions consistently to FastAPI HTTPException status codes."""
    if isinstance(exc, HostAuthError):
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if isinstance(exc, PlanNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    raise HTTPException(status_code=400, detail=str(exc)) from exc


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    """Ensure LocalStack table exists if reachable, without seeding fake data."""
    db.ensure_table_exists()
    db.get_storage_status()
    yield


app = FastAPI(
    title="Table & Traffic Sync",
    description="Global group coordination, minimax centroid fairness, and live traffic planner.",
    version="4.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health_check():
    """Return server, storage, and geo provider health."""
    return {
        "status": "ok",
        "storage_mode": db.get_storage_status(),
        "geo_provider": get_active_geo_provider(),
        "geo_provider_label": get_geo_provider_label(),
    }


@app.get("/places/search")
def search_places_route(
    q: str = Query(default=""),
    limit: int = Query(default=5, ge=1, le=10),
    lat: Optional[float] = Query(default=None),
    lng: Optional[float] = Query(default=None),
    lon: Optional[float] = Query(default=None),
):
    """Global place search backed by Amazon Location or Photon (OpenStreetMap)."""
    try:
        resolved_lng = lng if lng is not None else lon
        return handle_search_places(query=q, limit=limit, lat=lat, lng=resolved_lng)
    except Exception as exc:
        _raise_http_for_error(exc)


@app.get("/places/reverse")
def reverse_place_route(
    lat: float = Query(...),
    lng: Optional[float] = Query(default=None),
    lon: Optional[float] = Query(default=None),
):
    """Reverse geocode coordinates backed by Amazon Location or Photon (OpenStreetMap)."""
    try:
        resolved_lng = lng if lng is not None else lon
        return handle_reverse_place(lat=lat, lng=resolved_lng)
    except Exception as exc:
        _raise_http_for_error(exc)


@app.get("/plans")
def get_plans_route(current_time: Optional[str] = Query(default=None)):
    """Fetch active rooms with live Leave-Now calculations."""
    try:
        return handle_get_plans(current_time=current_time)
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/plans")
def post_plan_route(
    payload: Dict[str, Any],
    x_host_token: Optional[str] = Header(default=""),
    current_time: Optional[str] = Query(default=None),
):
    """Create a new shareable room or update an existing room."""
    try:
        return handle_create_or_update_plan(
            payload, host_token=x_host_token, current_time=current_time
        )
    except Exception as exc:
        _raise_http_for_error(exc)


@app.get("/plans/{plan_id}")
def get_plan_by_id_route(
    plan_id: str, current_time: Optional[str] = Query(default=None)
):
    """Fetch a single room by plan_id."""
    try:
        return handle_get_plan(plan_id, current_time=current_time)
    except Exception as exc:
        _raise_http_for_error(exc)


@app.patch("/plans/{plan_id}")
def patch_plan_route(
    plan_id: str,
    payload: Dict[str, Any],
    x_host_token: Optional[str] = Header(default=""),
    current_time: Optional[str] = Query(default=None),
):
    """Update venue, timing, grace period, or parking buffer (host-protected)."""
    try:
        return handle_patch_plan(
            plan_id, payload, host_token=x_host_token, current_time=current_time
        )
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/plans/{plan_id}/notes")
def post_room_notes_route(
    plan_id: str,
    payload: Dict[str, Any],
    current_time: Optional[str] = Query(default=None),
):
    """Add or delete shared post-it notes (or update room_notes) for any room member."""
    try:
        return handle_update_room_notes(
            plan_id, payload, current_time=current_time
        )
    except Exception as exc:
        _raise_http_for_error(exc)


@app.delete("/plans/{plan_id}/notes/{note_id}")
def delete_room_note_route(
    plan_id: str,
    note_id: str,
    current_time: Optional[str] = Query(default=None),
):
    """Delete a shared post-it note by id."""
    try:
        return handle_update_room_notes(
            plan_id, {"delete_note_id": note_id}, current_time=current_time
        )
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/plans/{plan_id}/participants")
def post_participant_route(
    plan_id: str,
    payload: Dict[str, Any],
    current_time: Optional[str] = Query(default=None),
):
    """Join a room with nickname, {label, lat, lng} origin, mode, and optional constraints."""
    try:
        return handle_add_participant(
            plan_id, payload, current_time=current_time
        )
    except Exception as exc:
        _raise_http_for_error(exc)


@app.patch("/plans/{plan_id}/participants/{participant_id}")
def patch_participant_route(
    plan_id: str,
    participant_id: str,
    payload: Dict[str, Any],
    x_host_token: Optional[str] = Header(default=""),
    x_participant_token: Optional[str] = Header(default=""),
    current_time: Optional[str] = Query(default=None),
):
    """Edit a participant's details (host or matching participant token)."""
    try:
        return handle_update_participant(
            plan_id,
            participant_id,
            payload,
            host_token=x_host_token,
            participant_token=x_participant_token,
            current_time=current_time,
        )
    except Exception as exc:
        _raise_http_for_error(exc)


@app.delete("/plans/{plan_id}/participants/{participant_id}")
def delete_participant_route(
    plan_id: str,
    participant_id: str,
    x_host_token: Optional[str] = Header(default=""),
    x_participant_token: Optional[str] = Header(default=""),
    current_time: Optional[str] = Query(default=None),
):
    """Remove a participant (host token for others, or participant's own token)."""
    try:
        return handle_delete_participant(
            plan_id,
            participant_id,
            host_token=x_host_token,
            participant_token=x_participant_token,
            current_time=current_time,
        )
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/plans/{plan_id}/suggestions")
def post_suggestion_route(
    plan_id: str,
    payload: Dict[str, Any],
    current_time: Optional[str] = Query(default=None),
):
    """Add a custom venue suggestion with {label, lat, lng} to a room."""
    try:
        return handle_add_suggestion(plan_id, payload, current_time=current_time)
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/plans/{plan_id}/timings")
def post_timings_route(
    plan_id: str,
    payload: Dict[str, Any],
    current_time: Optional[str] = Query(default=None),
):
    """Add or remove candidate event time slots for a room."""
    try:
        return handle_manage_timings(plan_id, payload, current_time=current_time)
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/plans/{plan_id}/lock")
def post_lock_route(
    plan_id: str,
    payload: Dict[str, Any],
    x_host_token: Optional[str] = Header(default=""),
    current_time: Optional[str] = Query(default=None),
):
    """Lock or unlock venue & reservation time (host-protected via X-Host-Token)."""
    try:
        return handle_lock_plan(
            plan_id, payload, host_token=x_host_token, current_time=current_time
        )
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/plans/{plan_id}/traffic")
def post_plan_traffic_route(
    plan_id: str,
    payload: Dict[str, Any],
    current_time: Optional[str] = Query(default=None),
):
    """Report a live road traffic delay for a specific room."""
    try:
        return handle_report_traffic_delay(
            payload, plan_id=plan_id, current_time=current_time
        )
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/fairness")
def post_fairness_route(payload: Dict[str, Any]):
    """Score candidate spots using dynamic travel matrix and centroid minimax fairness."""
    try:
        return handle_fairness(payload)
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/simulate-spike")
def post_simulate_spike_route(
    payload: Dict[str, Any],
    current_time: Optional[str] = Query(default=None),
):
    """Backward-compatible route for reporting a live road traffic delay."""
    try:
        return handle_report_traffic_delay(payload, current_time=current_time)
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/reset-delays")
def post_reset_delays_route(
    payload: Optional[Dict[str, Any]] = None,
    current_time: Optional[str] = Query(default=None),
):
    """Clear active road traffic delay reports."""
    return handle_reset_delays(payload, current_time=current_time)


@app.get("/alerts")
def get_alerts_route(
    limit: int = Query(default=25, ge=1, le=100),
    plan_id: Optional[str] = Query(default=None),
):
    """Fetch recent alert log entries, optionally filtered by plan_id."""
    return handle_get_alerts(limit=limit, plan_id=plan_id)


@app.post("/scheduled-check")
def post_scheduled_check_route():
    """Trigger the EventBridge scheduled check manually for local testing."""
    return run_scheduled_check()


@app.get("/")
def serve_index():
    """Serve frontend/index.html at root."""
    return FileResponse(FRONTEND_DIR / "index.html")


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
