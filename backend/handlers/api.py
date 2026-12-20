"""AWS Lambda and API Gateway compatible handlers for global Table & Traffic Sync."""

from datetime import datetime, timezone
import hmac
import json
import logging
import os
import secrets
import uuid

try:
    import boto3
except ImportError:
    boto3 = None

from backend.core import db
from backend.core.fairness import score_candidate_spots
from backend.core.geo_provider import (
    get_active_geo_provider,
    get_geo_provider_label,
    get_traffic_source_tag,
    normalize_location,
    reverse_geocode,
    search_places,
)
from backend.core.sync_engine import (
    evaluate_plan_sync,
    format_minutes_to_hhmm,
    normalize_transport_mode,
    parse_datetime_with_base,
    parse_time_to_minutes,
)
from backend.data.presets import (
    DEFAULT_CANDIDATE_TIMINGS,
    get_occasion_preset,
    get_occasion_presets,
)

logger = logging.getLogger("table_traffic_sync.api")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)

CORS_HEADERS = {
    "Content-Type": "application/json",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": (
        "Content-Type,Authorization,X-Amz-Date,X-Api-Key,"
        "X-Amz-Security-Token,X-Host-Token,X-Participant-Token"
    ),
    "Access-Control-Allow-Methods": "GET,POST,PATCH,DELETE,OPTIONS",
}


class HostAuthError(PermissionError):
    """Raised when a protected action is missing or has an invalid token."""


class PlanNotFoundError(LookupError):
    """Raised when a requested room/plan_id does not exist."""


def _utc_timestamp_iso():
    """Return current UTC ISO-8601 timestamp string."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _generate_room_id(occasion_name):
    """Generate a short non-guessable room id prefixed by occasion."""
    preset = get_occasion_preset(occasion_name)
    prefix = preset.get("prefix", "dinner")
    return f"{prefix}-{secrets.token_hex(2)}"


def _require_plan(plan_id):
    """Fetch a plan by id or raise PlanNotFoundError."""
    plan = db.get_plan(plan_id)
    if not plan:
        raise PlanNotFoundError(f"Room '{plan_id}' was not found or has expired.")
    return plan


def _is_valid_host_token(plan_record, provided_token):
    """Check whether provided_token matches room host_token."""
    expected_token = str(plan_record.get("host_token") or "")
    candidate_token = str(provided_token or "").strip()
    if not expected_token or not candidate_token:
        return False
    return hmac.compare_digest(expected_token, candidate_token)


def _verify_host_token(plan_record, provided_token):
    """Validate X-Host-Token against stored room host_token."""
    if not _is_valid_host_token(plan_record, provided_token):
        raise HostAuthError("Valid host token required for this action.")


def _normalize_participant_payload(
    raw_item, default_id=None, force_host=None, preserve_token=None
):
    """Normalize and validate an incoming global participant dictionary."""
    raw_origin = raw_item.get("origin")
    if not isinstance(raw_origin, dict) and raw_item.get("lat") is not None:
        raw_origin = {
            "label": raw_item.get("origin_zone") or raw_item.get("label") or "",
            "lat": raw_item.get("lat"),
            "lng": raw_item.get("lng"),
        }
    origin = normalize_location(raw_origin)

    mode = normalize_transport_mode(raw_item.get("mode", "car"))
    name = str(
        raw_item.get("name")
        or raw_item.get("label")
        or raw_item.get("guest_name")
        or ""
    ).strip()
    if not name:
        raise ValueError("Participant nickname cannot be empty.")

    earliest_leave = str(raw_item.get("earliest_leave") or "").strip()
    if earliest_leave:
        earliest_leave = format_minutes_to_hhmm(parse_time_to_minutes(earliest_leave))

    must_leave_by = str(raw_item.get("must_leave_by") or "").strip()
    if must_leave_by:
        must_leave_by = format_minutes_to_hhmm(parse_time_to_minutes(must_leave_by))

    participant_id = str(
        raw_item.get("id")
        or raw_item.get("car_id")
        or default_id
        or f"p-{uuid.uuid4().hex[:6]}"
    )

    is_host = (
        bool(force_host)
        if force_host is not None
        else bool(raw_item.get("is_host", False))
    )

    participant_token = preserve_token or str(
        raw_item.get("participant_token") or secrets.token_urlsafe(12)
    )

    return {
        "id": participant_id,
        "name": name,
        "origin": origin,
        "mode": mode,
        "earliest_leave": earliest_leave,
        "must_leave_by": must_leave_by,
        "is_host": is_host,
        "participant_token": participant_token,
    }


def _strip_sensitive_fields_from_evaluated(evaluated_plan):
    """Ensure evaluated response never exposes host_token or participant_token."""
    evaluated_plan.pop("host_token", None)
    for person in evaluated_plan.get("participants", []):
        person.pop("participant_token", None)
    return evaluated_plan


def _enrich_plan_with_fairness(evaluated_plan, plan_record):
    """Attach global minimax fairness rankings whenever 1+ participant exists."""
    participants = plan_record.get("participants") or plan_record.get("cars") or []
    suggestions = plan_record.get("suggestions") or []
    if 1 <= len(participants) <= 12:
        evaluated_plan["fairness"] = score_candidate_spots(
            participants=participants,
            suggestions=suggestions,
            live_delays=plan_record.get("live_delays"),
            occasion=plan_record.get("occasion"),
            parking_buffer_mins=int(plan_record.get("parking_buffer_mins", 10)),
        )
    else:
        evaluated_plan["fairness"] = {
            "rankings": [],
            "centroid": None,
            "recommended_name": "",
            "recommended_location": None,
            "is_fallback": True,
            "fallback_reason": "Add at least 1 participant to evaluate fair local regions.",
        }
    return _strip_sensitive_fields_from_evaluated(evaluated_plan)


def _provider_meta():
    """Return active storage and geo-provider metadata."""
    return {
        "storage_mode": db.get_storage_status(),
        "geo_provider": get_active_geo_provider(),
        "geo_provider_label": get_geo_provider_label(),
        "traffic_source": get_traffic_source_tag(),
    }


def _publish_sns_notification(subject, message_payload):
    """Best-effort SNS publish when SNS_TOPIC_ARN is configured."""
    topic_arn = os.environ.get("SNS_TOPIC_ARN", "").strip()
    endpoint_url = os.environ.get("AWS_ENDPOINT_URL", "").strip()
    region_name = os.environ.get(
        "AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "ap-south-1")
    )

    if not topic_arn or boto3 is None:
        return False

    try:
        kwargs = {"region_name": region_name}
        if endpoint_url:
            kwargs["endpoint_url"] = endpoint_url
            kwargs["aws_access_key_id"] = os.environ.get("AWS_ACCESS_KEY_ID", "test")
            kwargs["aws_secret_access_key"] = os.environ.get(
                "AWS_SECRET_ACCESS_KEY", "test"
            )
        sns_client = boto3.client("sns", **kwargs)
        sns_client.publish(
            TopicArn=topic_arn,
            Subject=subject[:100],
            Message=json.dumps(message_payload),
        )
        return True
    except Exception as exc:
        logger.warning("SNS publish skipped (%s); alert persisted to log.", str(exc))
        return False


def create_alert_entry(
    source,
    severity,
    plan_id,
    restaurant_name,
    overall_status,
    message,
    zone=None,
    delay_mins=0,
    affected_cars=None,
):
    """Create and persist an SNS-style alert entry."""
    label = restaurant_name or "Unselected Venue"
    entry = {
        "alert_id": f"sns-{uuid.uuid4().hex[:8]}",
        "timestamp": _utc_timestamp_iso(),
        "source": source,
        "topic": "TableSyncTrafficAlerts",
        "severity": severity,
        "plan_id": plan_id,
        "restaurant_name": label,
        "overall_status": overall_status,
        "zone": zone,
        "delay_mins": int(delay_mins),
        "affected_cars": list(affected_cars or []),
        "message": message,
    }
    db.append_alert(entry)
    _publish_sns_notification(
        subject=f"[{severity}] {label}: {overall_status}",
        message_payload=entry,
    )
    return entry


def handle_search_places(query, limit=5, lat=None, lng=None):
    """Handle GET /places/search?q=<query>&lat=<lat>&lng=<lng>."""
    results = search_places(query=query, limit=limit, lat=lat, lng=lng)
    meta = _provider_meta()
    return {
        "query": str(query or "").strip(),
        "results": results,
        "geo_provider": meta["geo_provider"],
        "geo_provider_label": meta["geo_provider_label"],
    }


def handle_reverse_place(lat, lng):
    """Handle GET /places/reverse?lat=<lat>&lng=<lng>."""
    if lat is None or lng is None or str(lat).strip() == "" or str(lng).strip() == "":
        raise ValueError("Both lat and lng query parameters are required.")
    result = reverse_geocode(lat=lat, lng=lng)
    meta = _provider_meta()
    return {
        "result": result,
        "geo_provider": meta["geo_provider"],
        "geo_provider_label": meta["geo_provider_label"],
    }


def handle_create_or_update_plan(payload, host_token="", current_time=None):
    """Handle POST /plans: create a blank global room or update an existing room."""
    requested_plan_id = str(payload.get("plan_id") or "").strip()
    existing = db.get_plan(requested_plan_id) if requested_plan_id else None
    is_new_room = existing is None or bool(payload.get("create_new", False))

    occasion = str(
        payload.get("occasion")
        or (existing.get("occasion") if existing else "Dinner")
    ).strip() or "Dinner"
    preset = get_occasion_preset(occasion)

    if is_new_room:
        plan_id = (
            requested_plan_id
            if (requested_plan_id and existing is None)
            else _generate_room_id(occasion)
        )
        new_host_token = secrets.token_urlsafe(18)

        raw_participants = payload.get("participants") or payload.get("cars")
        if not raw_participants:
            host_name = str(payload.get("host_name") or "").strip()
            if not host_name:
                raise ValueError("Host nickname is required to create a room.")
            host_origin = payload.get("host_origin")
            if not isinstance(host_origin, dict):
                raise ValueError(
                    "Please search and select a valid starting location for the host."
                )
            host_mode = str(payload.get("host_mode") or "car").strip()
            raw_participants = [
                {
                    "id": "p-1",
                    "name": host_name,
                    "origin": host_origin,
                    "mode": host_mode,
                    "earliest_leave": payload.get("earliest_leave", ""),
                    "must_leave_by": payload.get("must_leave_by", ""),
                    "is_host": True,
                }
            ]

        normalized_participants = [
            _normalize_participant_payload(
                raw_participants[i],
                default_id=f"p-{i + 1}",
                force_host=(True if i == 0 and "is_host" not in raw_participants[i] else None),
            )
            for i in range(len(raw_participants))
        ]

        venue_name = str(
            payload.get("venue_name") or payload.get("restaurant_name") or ""
        ).strip()
        raw_venue_loc = payload.get("venue_location")
        venue_location = (
            normalize_location(raw_venue_loc)
            if isinstance(raw_venue_loc, dict) and raw_venue_loc.get("lat") is not None
            else None
        )

        event_datetime = str(payload.get("event_datetime") or "").strip()
        reservation_time = str(payload.get("reservation_time") or "").strip()
        if event_datetime:
            parsed_dt = parse_datetime_with_base(event_datetime)
            event_datetime = parsed_dt.strftime("%Y-%m-%dT%H:%M")
            reservation_time = format_minutes_to_hhmm(
                (parsed_dt.hour * 60) + parsed_dt.minute
            )
        elif reservation_time:
            reservation_time = format_minutes_to_hhmm(
                parse_time_to_minutes(reservation_time)
            )

        candidate_times = list(
            payload.get("candidate_times") or DEFAULT_CANDIDATE_TIMINGS
        )

        plan_record = {
            "plan_id": plan_id,
            "occasion": occasion,
            "room_notes": str(payload.get("room_notes") or "").strip(),
            "notes": list(payload.get("notes") or []),
            "host_token": new_host_token,
            "is_locked": bool(payload.get("is_locked", False)),
            "needs_review": False,
            "venue_name": venue_name,
            "venue_location": venue_location,
            "event_datetime": event_datetime,
            "reservation_time": reservation_time,
            "reference_time": str(payload.get("reference_time") or "").strip(),
            "grace_period_mins": int(
                payload.get("grace_period_mins", preset["grace_period_mins"])
            ),
            "parking_buffer_mins": int(payload.get("parking_buffer_mins", 10)),
            "congestion_buffer_mins": int(
                payload.get("congestion_buffer_mins", preset["congestion_buffer_mins"])
            ),
            "live_delays": dict(payload.get("live_delays") or {}),
            "live_delay_notes": dict(payload.get("live_delay_notes") or {}),
            "candidate_times": candidate_times,
            "suggestions": list(payload.get("suggestions") or []),
            "participants": normalized_participants,
        }
        saved_record = db.save_plan(plan_record)
        evaluated = evaluate_plan_sync(saved_record, current_time=current_time)
        _enrich_plan_with_fairness(evaluated, saved_record)
        meta = _provider_meta()
        return {
            "plan": evaluated,
            "host_token": new_host_token,
            "host_participant_id": normalized_participants[0]["id"],
            "host_participant_token": normalized_participants[0]["participant_token"],
            "occasions": get_occasion_presets(),
            **meta,
        }

    _verify_host_token(existing, host_token)
    return _apply_plan_updates(existing, payload, current_time=current_time)


def _apply_plan_updates(existing, payload, current_time=None):
    """Apply validated venue/timing/settings edits to an existing plan record."""
    if "occasion" in payload and str(payload["occasion"]).strip():
        existing["occasion"] = str(payload["occasion"]).strip()

    if "room_notes" in payload:
        existing["room_notes"] = str(payload["room_notes"] or "").strip()

    if "venue_name" in payload or "restaurant_name" in payload:
        new_venue_name = str(
            payload.get("venue_name")
            if "venue_name" in payload
            else payload.get("restaurant_name", "")
        ).strip()
        existing["venue_name"] = new_venue_name

    if "venue_location" in payload:
        raw_loc = payload["venue_location"]
        if raw_loc is None or raw_loc == "":
            existing["venue_location"] = None
        else:
            existing["venue_location"] = normalize_location(raw_loc)

    if "event_datetime" in payload:
        raw_dt = str(payload["event_datetime"] or "").strip()
        if raw_dt:
            parsed_dt = parse_datetime_with_base(raw_dt)
            existing["event_datetime"] = parsed_dt.strftime("%Y-%m-%dT%H:%M")
            existing["reservation_time"] = format_minutes_to_hhmm(
                (parsed_dt.hour * 60) + parsed_dt.minute
            )
        else:
            existing["event_datetime"] = ""
            if "reservation_time" not in payload:
                existing["reservation_time"] = ""

    if "reservation_time" in payload and not payload.get("event_datetime"):
        raw_res = str(payload["reservation_time"] or "").strip()
        if raw_res:
            hhmm = format_minutes_to_hhmm(parse_time_to_minutes(raw_res))
            existing["reservation_time"] = hhmm
            existing["event_datetime"] = ""
        else:
            existing["reservation_time"] = ""
            existing["event_datetime"] = ""

    if "grace_period_mins" in payload:
        existing["grace_period_mins"] = max(0, int(payload["grace_period_mins"]))

    if "parking_buffer_mins" in payload:
        existing["parking_buffer_mins"] = max(0, int(payload["parking_buffer_mins"]))

    if "congestion_buffer_mins" in payload:
        existing["congestion_buffer_mins"] = max(
            0, int(payload["congestion_buffer_mins"])
        )

    if "candidate_times" in payload and isinstance(payload["candidate_times"], list):
        existing["candidate_times"] = [
            format_minutes_to_hhmm(parse_time_to_minutes(t))
            for t in payload["candidate_times"]
            if str(t).strip()
        ]

    if "reference_time" in payload:
        existing["reference_time"] = str(payload["reference_time"] or "").strip()

    saved_record = db.save_plan(existing)
    evaluated = evaluate_plan_sync(saved_record, current_time=current_time)
    _enrich_plan_with_fairness(evaluated, saved_record)

    return {
        "plan": evaluated,
        **_provider_meta(),
    }


def handle_patch_plan(plan_id, payload, host_token="", current_time=None):
    """Handle PATCH /plans/{plan_id} (host-protected venue/time/settings edits)."""
    existing = _require_plan(plan_id)
    _verify_host_token(existing, host_token)
    return _apply_plan_updates(existing, payload, current_time=current_time)


def handle_update_room_notes(plan_id, payload, current_time=None):
    """Handle POST /plans/{plan_id}/notes to add/delete post-it notes or update room_notes."""
    existing = _require_plan(plan_id)
    notes_list = list(existing.get("notes") or [])

    delete_note_id = str(
        payload.get("delete_note_id") or payload.get("remove_note_id") or ""
    ).strip()
    add_payload = payload.get("add_note")
    raw_text = (
        add_payload.get("text")
        if isinstance(add_payload, dict)
        else (add_payload if isinstance(add_payload, str) else payload.get("text"))
    )

    if delete_note_id:
        notes_list = [n for n in notes_list if str(n.get("id")) != delete_note_id]
        existing["notes"] = notes_list
    elif raw_text is not None:
        note_text = str(raw_text).strip()
        if not note_text:
            raise ValueError("Note text cannot be empty.")
        author = str(
            (add_payload.get("author") if isinstance(add_payload, dict) else None)
            or payload.get("author")
            or ""
        ).strip()
        notes_list.append(
            {
                "id": f"note-{uuid.uuid4().hex[:6]}",
                "text": note_text,
                "author": author,
                "created_at": _utc_timestamp_iso(),
            }
        )
        existing["notes"] = notes_list
    elif "room_notes" in payload:
        existing["room_notes"] = str(payload.get("room_notes") or "").strip()

    saved_record = db.save_plan(existing)
    evaluated = evaluate_plan_sync(saved_record, current_time=current_time)
    _enrich_plan_with_fairness(evaluated, saved_record)
    return {
        "plan": evaluated,
        **_provider_meta(),
    }


def handle_get_plans(current_time=None):
    """Handle GET /plans logic."""
    stored_plans = db.list_plans()
    evaluated_plans = []
    for i in range(len(stored_plans)):
        evaluated = evaluate_plan_sync(stored_plans[i], current_time=current_time)
        evaluated_plans.append(_enrich_plan_with_fairness(evaluated, stored_plans[i]))

    return {
        "plans": evaluated_plans,
        "occasions": get_occasion_presets(),
        **_provider_meta(),
    }


def handle_get_plan(plan_id, current_time=None):
    """Handle GET /plans/{plan_id} logic."""
    plan_record = _require_plan(plan_id)
    evaluated = evaluate_plan_sync(plan_record, current_time=current_time)
    _enrich_plan_with_fairness(evaluated, plan_record)
    return {
        "plan": evaluated,
        "occasions": get_occasion_presets(),
        **_provider_meta(),
    }


def handle_add_participant(plan_id, payload, current_time=None):
    """Handle POST /plans/{plan_id}/participants with lock needs_review handling."""
    plan_record = _require_plan(plan_id)
    existing_participants = list(
        plan_record.get("participants") or plan_record.get("cars") or []
    )
    if len(existing_participants) >= 12:
        raise ValueError("Rooms support up to 12 participants.")

    new_participant = _normalize_participant_payload(
        payload,
        default_id=f"p-{uuid.uuid4().hex[:6]}",
        force_host=False,
    )
    participant_token = new_participant["participant_token"]

    existing_participants.append(new_participant)
    plan_record["participants"] = existing_participants

    if plan_record.get("is_locked"):
        plan_record["needs_review"] = True

    saved_record = db.save_plan(plan_record)
    evaluated = evaluate_plan_sync(saved_record, current_time=current_time)
    _enrich_plan_with_fairness(evaluated, saved_record)

    sanitized_participant = dict(new_participant)
    sanitized_participant.pop("participant_token", None)

    return {
        "plan": evaluated,
        "participant": sanitized_participant,
        "participant_token": participant_token,
        "needs_review": evaluated["needs_review"],
        **_provider_meta(),
    }


def _authorize_participant_mutation(
    plan_record, target_participant, host_token, participant_token
):
    """Allow mutation if caller holds room host_token OR the participant's own token."""
    if _is_valid_host_token(plan_record, host_token):
        return True
    expected_pt = str(target_participant.get("participant_token") or "")
    candidate_pt = str(participant_token or "").strip()
    if expected_pt and candidate_pt and hmac.compare_digest(expected_pt, candidate_pt):
        return True
    raise HostAuthError(
        "Host token or matching participant token required to modify this entry."
    )


def handle_update_participant(
    plan_id,
    participant_id,
    payload,
    host_token="",
    participant_token="",
    current_time=None,
):
    """Handle PATCH /plans/{plan_id}/participants/{participant_id}."""
    plan_record = _require_plan(plan_id)
    participants = list(
        plan_record.get("participants") or plan_record.get("cars") or []
    )
    target_idx = -1
    for i in range(len(participants)):
        if str(participants[i].get("id", participants[i].get("car_id"))) == str(
            participant_id
        ):
            target_idx = i
            break

    if target_idx == -1:
        raise ValueError(f"Participant '{participant_id}' not found.")

    target = participants[target_idx]
    _authorize_participant_mutation(
        plan_record, target, host_token, participant_token
    )

    merged = dict(target)
    for field in ("name", "origin", "mode", "earliest_leave", "must_leave_by"):
        if field in payload:
            merged[field] = payload[field]

    updated_entry = _normalize_participant_payload(
        merged,
        default_id=target.get("id"),
        force_host=bool(target.get("is_host", False)),
        preserve_token=target.get("participant_token"),
    )
    participants[target_idx] = updated_entry
    plan_record["participants"] = participants

    saved_record = db.save_plan(plan_record)
    evaluated = evaluate_plan_sync(saved_record, current_time=current_time)
    _enrich_plan_with_fairness(evaluated, saved_record)

    return {
        "plan": evaluated,
        **_provider_meta(),
    }


def handle_delete_participant(
    plan_id,
    participant_id,
    host_token="",
    participant_token="",
    current_time=None,
):
    """Handle DELETE /plans/{plan_id}/participants/{participant_id}."""
    plan_record = _require_plan(plan_id)
    existing_participants = list(
        plan_record.get("participants") or plan_record.get("cars") or []
    )
    target = None
    remaining = []
    for p in existing_participants:
        if str(p.get("id", p.get("car_id"))) == str(participant_id):
            target = p
        else:
            remaining.append(p)

    if target is None:
        raise ValueError(f"Participant '{participant_id}' not found.")

    _authorize_participant_mutation(
        plan_record, target, host_token, participant_token
    )

    if not remaining:
        raise ValueError("Cannot remove the last participant from a room.")

    plan_record["participants"] = remaining
    saved_record = db.save_plan(plan_record)
    evaluated = evaluate_plan_sync(saved_record, current_time=current_time)
    _enrich_plan_with_fairness(evaluated, saved_record)

    return {
        "plan": evaluated,
        **_provider_meta(),
    }


def handle_add_suggestion(plan_id, payload, current_time=None):
    """Handle POST /plans/{plan_id}/suggestions storing { label, lat, lng }."""
    plan_record = _require_plan(plan_id)
    venue_name = str(payload.get("venue_name") or "").strip()
    raw_loc = payload.get("location") or payload.get("venue_location")
    if not isinstance(raw_loc, dict) and payload.get("lat") is not None:
        raw_loc = {
            "label": payload.get("venue_zone") or venue_name,
            "lat": payload.get("lat"),
            "lng": payload.get("lng"),
        }
    location = normalize_location(raw_loc)

    if not venue_name:
        venue_name = location["label"].split(",")[0].strip()

    proposed_time = str(payload.get("proposed_time") or "").strip()
    suggested_by = str(payload.get("suggested_by") or "Guest").strip()
    notes = str(payload.get("notes") or "").strip()

    proposed_hhmm = (
        format_minutes_to_hhmm(parse_time_to_minutes(proposed_time))
        if proposed_time
        else ""
    )
    suggestion = {
        "id": f"sug-{uuid.uuid4().hex[:6]}",
        "venue_name": venue_name,
        "location": location,
        "proposed_time": proposed_hhmm,
        "suggested_by": suggested_by,
        "notes": notes,
    }
    suggestions = list(plan_record.get("suggestions") or [])
    suggestions.append(suggestion)
    plan_record["suggestions"] = suggestions

    saved_record = db.save_plan(plan_record)
    evaluated = evaluate_plan_sync(saved_record, current_time=current_time)
    _enrich_plan_with_fairness(evaluated, saved_record)

    return {
        "plan": evaluated,
        "suggestion": suggestion,
        **_provider_meta(),
    }


def handle_manage_timings(plan_id, payload, current_time=None):
    """Handle POST /plans/{plan_id}/timings to add or remove candidate time slots."""
    plan_record = _require_plan(plan_id)
    timings = list(plan_record.get("candidate_times") or DEFAULT_CANDIDATE_TIMINGS)

    add_time = str(payload.get("add_time") or "").strip()
    remove_time = str(payload.get("remove_time") or "").strip()

    if add_time:
        hhmm = format_minutes_to_hhmm(parse_time_to_minutes(add_time))
        if hhmm not in timings:
            timings.append(hhmm)
    if remove_time:
        hhmm = format_minutes_to_hhmm(parse_time_to_minutes(remove_time))
        timings = [t for t in timings if t != hhmm]

    plan_record["candidate_times"] = sorted(timings)
    saved_record = db.save_plan(plan_record)
    evaluated = evaluate_plan_sync(saved_record, current_time=current_time)
    _enrich_plan_with_fairness(evaluated, saved_record)

    return {
        "plan": evaluated,
        **_provider_meta(),
    }


def handle_lock_plan(plan_id, payload, host_token="", current_time=None):
    """Handle POST /plans/{plan_id}/lock (host-protected via X-Host-Token)."""
    plan_record = _require_plan(plan_id)
    _verify_host_token(plan_record, host_token)

    if "venue_name" in payload or "restaurant_name" in payload:
        new_venue = str(
            payload.get("venue_name") or payload.get("restaurant_name") or ""
        ).strip()
        if new_venue:
            plan_record["venue_name"] = new_venue

    if "venue_location" in payload and payload["venue_location"]:
        plan_record["venue_location"] = normalize_location(payload["venue_location"])

    if "event_datetime" in payload and payload["event_datetime"]:
        parsed_dt = parse_datetime_with_base(payload["event_datetime"])
        plan_record["event_datetime"] = parsed_dt.strftime("%Y-%m-%dT%H:%M")
        plan_record["reservation_time"] = format_minutes_to_hhmm(
            (parsed_dt.hour * 60) + parsed_dt.minute
        )
    elif "reservation_time" in payload and payload["reservation_time"]:
        plan_record["reservation_time"] = format_minutes_to_hhmm(
            parse_time_to_minutes(payload["reservation_time"])
        )

    if payload.get("acknowledge_review"):
        plan_record["needs_review"] = False
    else:
        desired_lock = bool(payload.get("is_locked", True))
        if desired_lock:
            if not plan_record.get("venue_location") or not plan_record.get(
                "venue_name"
            ):
                raise ValueError(
                    "Select a venue name and location before locking the plan."
                )
        plan_record["is_locked"] = desired_lock
        plan_record["needs_review"] = False

    saved_record = db.save_plan(plan_record)
    evaluated = evaluate_plan_sync(saved_record, current_time=current_time)
    _enrich_plan_with_fairness(evaluated, saved_record)

    return {
        "plan": evaluated,
        **_provider_meta(),
    }


def handle_fairness(payload):
    """Handle POST /fairness with dynamic global participant coordinates."""
    participants = payload.get("participants") or []
    suggestions = payload.get("suggestions") or []
    extra_candidates = payload.get("candidates") or []
    live_delays = payload.get("live_delays") or {}
    occasion = payload.get("occasion")
    parking_buffer_mins = int(payload.get("parking_buffer_mins", 10))

    fairness_report = score_candidate_spots(
        participants=participants,
        suggestions=suggestions,
        extra_candidates=extra_candidates,
        live_delays=live_delays,
        occasion=occasion,
        parking_buffer_mins=parking_buffer_mins,
    )

    return {
        "fairness": fairness_report,
        **_provider_meta(),
    }


def handle_report_traffic_delay(payload, plan_id=None, current_time=None):
    """Handle live road traffic delay reports for any area/corridor globally."""
    zone = str(payload.get("zone") or payload.get("area") or "All road routes").strip()
    delay_mins = max(0, int(payload.get("delay_mins", 15)))
    note = str(payload.get("note") or "").strip()
    reported_by = str(payload.get("reported_by") or "Group update").strip()
    target_plan_id = plan_id or payload.get("plan_id")

    if target_plan_id:
        plans = [_require_plan(target_plan_id)]
    else:
        plans = db.list_plans()

    if not plans:
        raise PlanNotFoundError("No active room found to update traffic delays.")

    evaluated_plans = []
    latest_alert = None

    for i in range(len(plans)):
        plan_item = plans[i]
        delays = dict(plan_item.get("live_delays") or {})
        notes = dict(plan_item.get("live_delay_notes") or {})

        if delay_mins == 0:
            delays.pop(zone, None)
            notes.pop(zone, None)
        else:
            delays[zone] = delay_mins
            if note:
                notes[zone] = note
            else:
                notes.pop(zone, None)

        plan_item["live_delays"] = delays
        plan_item["live_delay_notes"] = notes
        saved_record = db.save_plan(plan_item)

        evaluated = evaluate_plan_sync(saved_record, current_time=current_time)
        _enrich_plan_with_fairness(evaluated, saved_record)
        evaluated_plans.append(evaluated)

        affected_names = [
            f"{p['name']} ({p['mode']})"
            for p in evaluated["participants"]
            if p["live_delay_mins"] > 0
        ]
        risk_names = [
            f"{p['name']} ({p['mode'].title()})"
            for p in evaluated["participants"]
            if p["status"] in ("AT_RISK", "MISSED_GRACE")
        ]
        metro_names = [
            p["name"] for p in evaluated["participants"] if p["mode"] == "metro"
        ]

        if delay_mins == 0:
            severity = "INFO"
            message = f"Cleared road delay report for {zone}."
        else:
            if evaluated["overall_status"] == "MISSED_GRACE":
                severity = "CRITICAL"
            elif evaluated["overall_status"] == "AT_RISK":
                severity = "WARNING"
            else:
                severity = "INFO"

            bike_delta = round(delay_mins * 0.5)
            note_clause = f' — "{note}"' if note else ""
            mode_summary = f"Car +{delay_mins}m, Bike +{bike_delta}m, Metro +0m"
            metro_note = (
                f" Metro ({', '.join(metro_names)}) unaffected."
                if metro_names
                else ""
            )
            impact_note = (
                f"At risk: {', '.join(risk_names)}."
                if risk_names
                else f"Updated {len(affected_names)} road trip(s)."
            )
            venue_label = evaluated["venue_name"] or "Group meetup"
            message = (
                f"[{reported_by}] +{delay_mins}m delay in {zone}{note_clause} "
                f"({mode_summary}). {venue_label}: {evaluated['overall_status']}. "
                f"{impact_note}{metro_note}"
            )

        latest_alert = create_alert_entry(
            source="LiveTrafficReport",
            severity=severity,
            plan_id=evaluated["plan_id"],
            restaurant_name=evaluated["venue_name"],
            overall_status=evaluated["overall_status"],
            zone=zone,
            delay_mins=delay_mins,
            affected_cars=risk_names or affected_names,
            message=message,
        )

    return {
        "plan": evaluated_plans[0],
        "plans": evaluated_plans,
        "alert": latest_alert,
        "alerts": db.list_alerts(),
        **_provider_meta(),
    }


def handle_reset_delays(payload=None, current_time=None):
    """Clear all live traffic delays across active plans or one plan."""
    target_plan_id = payload.get("plan_id") if isinstance(payload, dict) else None
    plans = db.list_plans()
    if target_plan_id:
        plans = [p for p in plans if p.get("plan_id") == target_plan_id]

    evaluated_plans = []
    for i in range(len(plans)):
        plan_item = plans[i]
        plan_item["live_delays"] = {}
        plan_item["live_delay_notes"] = {}
        saved_record = db.save_plan(plan_item)
        evaluated = evaluate_plan_sync(saved_record, current_time=current_time)
        _enrich_plan_with_fairness(evaluated, saved_record)
        evaluated_plans.append(evaluated)

    if evaluated_plans:
        create_alert_entry(
            source="LiveTrafficReport",
            severity="INFO",
            plan_id=evaluated_plans[0]["plan_id"],
            restaurant_name=evaluated_plans[0]["venue_name"],
            overall_status=evaluated_plans[0]["overall_status"],
            zone=None,
            delay_mins=0,
            message="Cleared active road delay reports.",
        )

    return {
        "plan": evaluated_plans[0] if evaluated_plans else None,
        "plans": evaluated_plans,
        "alerts": db.list_alerts(),
        **_provider_meta(),
    }


def handle_get_alerts(limit=25, plan_id=None):
    """Handle GET /alerts logic, optionally filtered to one room."""
    alerts = db.list_alerts(limit=max(limit, 50))
    if plan_id:
        alerts = [a for a in alerts if a.get("plan_id") == plan_id]
    return {
        "alerts": alerts[:limit],
        **_provider_meta(),
    }


def _api_response(status_code, body_dict):
    """Format an API Gateway proxy response with CORS headers."""
    return {
        "statusCode": status_code,
        "headers": dict(CORS_HEADERS),
        "body": json.dumps(body_dict),
    }


def _extract_header(event, header_name):
    """Extract a header case-insensitively from API Gateway headers."""
    headers = event.get("headers") or {}
    target = header_name.lower()
    for key, value in headers.items():
        if str(key).lower() == target:
            return str(value)
    return ""


def lambda_handler(event, context):
    """AWS Lambda proxy handler for API Gateway REST/HTTP routes."""
    http_method = (
        event.get("httpMethod")
        or event.get("requestContext", {}).get("http", {}).get("method")
        or "GET"
    ).upper()
    raw_path = event.get("path") or event.get("rawPath") or "/"
    normalized_path = raw_path.rstrip("/") or "/"
    segments = [seg for seg in normalized_path.split("/") if seg]

    if http_method == "OPTIONS":
        return _api_response(200, {"ok": True})

    body_data = {}
    raw_body = event.get("body")
    if raw_body:
        try:
            body_data = json.loads(raw_body) if isinstance(raw_body, str) else raw_body
        except json.JSONDecodeError:
            return _api_response(400, {"error": "Invalid JSON request body."})

    host_token = _extract_header(event, "x-host-token")
    participant_token = _extract_header(event, "x-participant-token")
    query_params = event.get("queryStringParameters") or {}
    current_time = query_params.get("current_time")

    try:
        if http_method == "GET" and segments == ["places", "search"]:
            bias_lng = query_params.get("lng")
            if bias_lng is None:
                bias_lng = query_params.get("lon")
            return _api_response(
                200,
                handle_search_places(
                    query=query_params.get("q", ""),
                    limit=int(query_params.get("limit", 5)),
                    lat=query_params.get("lat"),
                    lng=bias_lng,
                ),
            )
        if http_method == "GET" and segments == ["places", "reverse"]:
            rev_lng = query_params.get("lng")
            if rev_lng is None:
                rev_lng = query_params.get("lon")
            return _api_response(
                200,
                handle_reverse_place(
                    lat=query_params.get("lat"),
                    lng=rev_lng,
                ),
            )
        if http_method == "GET" and segments == ["plans"]:
            return _api_response(200, handle_get_plans(current_time=current_time))
        if http_method == "POST" and segments == ["plans"]:
            return _api_response(
                200,
                handle_create_or_update_plan(
                    body_data, host_token=host_token, current_time=current_time
                ),
            )
        if http_method == "GET" and len(segments) == 2 and segments[0] == "plans":
            return _api_response(
                200, handle_get_plan(segments[1], current_time=current_time)
            )
        if http_method == "PATCH" and len(segments) == 2 and segments[0] == "plans":
            return _api_response(
                200,
                handle_patch_plan(
                    segments[1],
                    body_data,
                    host_token=host_token,
                    current_time=current_time,
                ),
            )
        if (
            http_method == "POST"
            and len(segments) == 3
            and segments[0] == "plans"
            and segments[2] == "notes"
        ):
            return _api_response(
                200,
                handle_update_room_notes(
                    segments[1], body_data, current_time=current_time
                ),
            )
        if (
            http_method == "DELETE"
            and len(segments) == 4
            and segments[0] == "plans"
            and segments[2] == "notes"
        ):
            return _api_response(
                200,
                handle_update_room_notes(
                    segments[1], {"delete_note_id": segments[3]}, current_time=current_time
                ),
            )
        if (
            http_method == "POST"
            and len(segments) == 3
            and segments[0] == "plans"
            and segments[2] == "participants"
        ):
            return _api_response(
                200,
                handle_add_participant(
                    segments[1], body_data, current_time=current_time
                ),
            )
        if (
            http_method == "PATCH"
            and len(segments) == 4
            and segments[0] == "plans"
            and segments[2] == "participants"
        ):
            return _api_response(
                200,
                handle_update_participant(
                    segments[1],
                    segments[3],
                    body_data,
                    host_token=host_token,
                    participant_token=participant_token,
                    current_time=current_time,
                ),
            )
        if (
            http_method == "DELETE"
            and len(segments) == 4
            and segments[0] == "plans"
            and segments[2] == "participants"
        ):
            return _api_response(
                200,
                handle_delete_participant(
                    segments[1],
                    segments[3],
                    host_token=host_token,
                    participant_token=participant_token,
                    current_time=current_time,
                ),
            )
        if (
            http_method == "POST"
            and len(segments) == 3
            and segments[0] == "plans"
            and segments[2] == "suggestions"
        ):
            return _api_response(
                200,
                handle_add_suggestion(
                    segments[1], body_data, current_time=current_time
                ),
            )
        if (
            http_method == "POST"
            and len(segments) == 3
            and segments[0] == "plans"
            and segments[2] == "timings"
        ):
            return _api_response(
                200,
                handle_manage_timings(
                    segments[1], body_data, current_time=current_time
                ),
            )
        if (
            http_method == "POST"
            and len(segments) == 3
            and segments[0] == "plans"
            and segments[2] == "lock"
        ):
            return _api_response(
                200,
                handle_lock_plan(
                    segments[1],
                    body_data,
                    host_token=host_token,
                    current_time=current_time,
                ),
            )
        if (
            http_method == "POST"
            and len(segments) == 3
            and segments[0] == "plans"
            and segments[2] == "traffic"
        ):
            return _api_response(
                200,
                handle_report_traffic_delay(
                    body_data, plan_id=segments[1], current_time=current_time
                ),
            )

        if http_method == "POST" and segments == ["fairness"]:
            return _api_response(200, handle_fairness(body_data))
        if http_method == "POST" and segments == ["simulate-spike"]:
            return _api_response(
                200,
                handle_report_traffic_delay(body_data, current_time=current_time),
            )
        if http_method == "POST" and segments == ["reset-delays"]:
            return _api_response(
                200, handle_reset_delays(body_data, current_time=current_time)
            )
        if http_method == "GET" and segments == ["alerts"]:
            return _api_response(
                200, handle_get_alerts(plan_id=query_params.get("plan_id"))
            )

        return _api_response(
            404,
            {"error": f"Route not found: {http_method} {normalized_path}"},
        )
    except HostAuthError as exc:
        return _api_response(403, {"error": str(exc)})
    except PlanNotFoundError as exc:
        return _api_response(404, {"error": str(exc)})
    except ValueError as exc:
        return _api_response(400, {"error": str(exc)})
    except Exception as exc:
        logger.exception("Unhandled error processing API request")
        return _api_response(500, {"error": f"Internal server error: {str(exc)}"})
