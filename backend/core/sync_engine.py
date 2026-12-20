"""Deterministic real-time transport-aware Leave-Now engine for any city."""

from datetime import datetime, timedelta

from backend.core.geo_provider import (
    calculate_travel_matrix,
    get_traffic_source_tag,
    normalize_location,
)
from backend.data.presets import (
    DEFAULT_CANDIDATE_TIMINGS,
    TRANSPORT_MODES,
    get_occasion_preset,
)

STATUS_RANK_MAP = {
    "ON_TRACK": 0,
    "AT_RISK": 1,
    "MISSED_GRACE": 2,
}

DINNER_DURATION_MINS = 75
BIKE_PARKING_BUFFER_MINS = 3
METRO_WALK_BUFFER_MINS = 8


def parse_time_to_minutes(time_value):
    """Parse HH:MM, 12-hour AM/PM, or ISO datetime string into minutes from midnight."""
    cleaned_value = ""
    is_pm = False
    is_am = False
    time_part = ""
    upper_part = ""
    parts = []
    hour_val = 0
    minute_val = 0
    total_minutes = 0

    if isinstance(time_value, datetime):
        total_minutes = (time_value.hour * 60) + time_value.minute
    else:
        cleaned_value = str(time_value).strip()
        if "T" in cleaned_value:
            time_part = cleaned_value.split("T", 1)[1]
            time_part = time_part.split("Z", 1)[0].split("+", 1)[0]
        else:
            time_part = cleaned_value

        upper_part = time_part.upper()
        if upper_part.endswith("PM"):
            is_pm = True
            time_part = upper_part[:-2].strip()
        elif upper_part.endswith("AM"):
            is_am = True
            time_part = upper_part[:-2].strip()

        parts = time_part.split(":")
        if len(parts) < 2:
            raise ValueError(f"Invalid time format: {time_value}")

        hour_val = int(parts[0])
        minute_val = int(parts[1])

        if is_pm and hour_val < 12:
            hour_val = hour_val + 12
        if is_am and hour_val == 12:
            hour_val = 0

        if hour_val < 0 or hour_val > 23 or minute_val < 0 or minute_val > 59:
            raise ValueError(f"Time out of range: {time_value}")

        total_minutes = (hour_val * 60) + minute_val

    return total_minutes


def parse_datetime_with_base(time_value, base_date=None):
    """Parse ISO datetime or HH:MM time string into a naive local datetime."""
    resolved_date = None
    cleaned_value = ""
    date_part = ""
    time_part = ""
    date_pieces = []
    minutes_val = 0
    hour_val = 0
    minute_val = 0
    parsed_dt = None

    resolved_date = base_date if base_date is not None else datetime.now().date()

    if isinstance(time_value, datetime):
        parsed_dt = time_value.replace(tzinfo=None, second=0, microsecond=0)
    else:
        cleaned_value = str(time_value).strip()
        if "T" in cleaned_value:
            date_part = cleaned_value.split("T", 1)[0]
            time_part = cleaned_value.split("T", 1)[1]
            date_pieces = date_part.split("-")
            if len(date_pieces) != 3:
                raise ValueError(f"Invalid ISO date format: {time_value}")
            minutes_val = parse_time_to_minutes(time_part)
            hour_val = minutes_val // 60
            minute_val = minutes_val % 60
            parsed_dt = datetime(
                int(date_pieces[0]),
                int(date_pieces[1]),
                int(date_pieces[2]),
                hour_val,
                minute_val,
            )
        else:
            minutes_val = parse_time_to_minutes(cleaned_value)
            hour_val = minutes_val // 60
            minute_val = minutes_val % 60
            parsed_dt = datetime(
                resolved_date.year,
                resolved_date.month,
                resolved_date.day,
                hour_val,
                minute_val,
            )

    return parsed_dt


def format_minutes_to_hhmm(total_minutes):
    """Format integer minutes from midnight into 24-hour HH:MM string."""
    normalized_minutes = 0
    hour_val = 0
    minute_val = 0
    formatted_time = ""

    normalized_minutes = int(total_minutes) % 1440
    hour_val = normalized_minutes // 60
    minute_val = normalized_minutes % 60
    formatted_time = f"{hour_val:02d}:{minute_val:02d}"

    return formatted_time


def format_minutes_to_display(total_minutes):
    """Format integer minutes from midnight into readable 12-hour clock string."""
    normalized_minutes = 0
    hour_24 = 0
    minute_val = 0
    period_label = "AM"
    hour_12 = 12
    display_time = ""

    normalized_minutes = int(total_minutes) % 1440
    hour_24 = normalized_minutes // 60
    minute_val = normalized_minutes % 60

    if hour_24 >= 12:
        period_label = "PM"
    hour_12 = hour_24 % 12
    if hour_12 == 0:
        hour_12 = 12

    display_time = f"{hour_12}:{minute_val:02d} {period_label}"

    return display_time


def format_datetime_display(target_dt, reference_dt=None):
    """Format datetime as '7:30 PM' when same day or 'Dec 24, 7:30 PM' if another day."""
    clock_str = ""
    month_label = ""
    formatted_str = ""

    clock_str = format_minutes_to_display((target_dt.hour * 60) + target_dt.minute)
    if reference_dt is not None and target_dt.date() != reference_dt.date():
        month_label = target_dt.strftime("%b %d")
        formatted_str = f"{month_label}, {clock_str}"
    else:
        formatted_str = clock_str

    return formatted_str


def normalize_transport_mode(raw_mode):
    """Normalize and validate participant transport mode."""
    cleaned_mode = ""
    cleaned_mode = str(raw_mode or "car").strip().lower()
    if cleaned_mode not in TRANSPORT_MODES:
        raise ValueError(
            f"Unsupported transport mode '{raw_mode}'. Expected one of {TRANSPORT_MODES}."
        )
    return cleaned_mode


def _resolve_participant_origin(participant_config):
    """Extract normalized { label, lat, lng } from a participant entry."""
    origin_raw = participant_config.get("origin")
    normalized = {}
    if isinstance(origin_raw, dict):
        normalized = normalize_location(origin_raw)
    elif participant_config.get("lat") is not None and participant_config.get("lng") is not None:
        normalized = normalize_location(
            {
                "label": participant_config.get("origin_zone")
                or participant_config.get("label")
                or "Guest Origin",
                "lat": participant_config["lat"],
                "lng": participant_config["lng"],
            }
        )
    else:
        raise ValueError("Participant origin must be a { label, lat, lng } object.")
    return normalized


def _resolve_venue_location(plan_data):
    """Extract optional normalized { label, lat, lng } for the selected venue."""
    raw_loc = plan_data.get("venue_location")
    resolved = None
    if isinstance(raw_loc, dict) and raw_loc.get("lat") is not None and raw_loc.get("lng") is not None:
        resolved = normalize_location(raw_loc)
    return resolved


def _lookup_live_delay_for_trip(origin_label, dest_label, live_delays):
    """Match active delay reports against origin, destination, or global corridor key."""
    total_delay_mins = 0
    delay_keys = []
    current_key = ""
    current_val = 0
    origin_lower = ""
    dest_lower = ""
    key_lower = ""

    if not live_delays:
        return 0

    origin_lower = str(origin_label or "").strip().lower()
    dest_lower = str(dest_label or "").strip().lower()
    delay_keys = list(live_delays.keys())

    for i in range(len(delay_keys)):
        current_key = delay_keys[i]
        current_val = max(0, int(live_delays.get(current_key, 0)))
        if current_val == 0:
            continue
        key_lower = str(current_key).strip().lower()
        if key_lower in ("all", "all road routes", "citywide"):
            total_delay_mins = total_delay_mins + current_val
        elif key_lower == origin_lower or key_lower == dest_lower:
            total_delay_mins = total_delay_mins + current_val
        elif key_lower and (key_lower in origin_lower or key_lower in dest_lower):
            total_delay_mins = total_delay_mins + current_val

    return total_delay_mins


def compute_mode_travel_breakdown(
    base_duration_mins,
    distance_km,
    transport_mode,
    parking_buffer_mins,
    congestion_buffer_mins,
    road_delay_mins,
    extra_delay_mins=0,
):
    """Apply Car/Bike/Metro congestion, delay, and last-mile buffer math to base matrix time."""
    normalized_mode = "car"
    safe_base_mins = 0
    safe_congestion_mins = 0
    safe_road_delay_mins = 0
    safe_extra_mins = 0
    applied_congestion_mins = 0
    applied_delay_mins = 0
    applied_buffer_mins = 0
    total_drive_mins = 0
    total_trip_mins = 0
    breakdown = {}

    normalized_mode = normalize_transport_mode(transport_mode)
    safe_base_mins = max(0, int(base_duration_mins))
    safe_congestion_mins = max(0, int(congestion_buffer_mins))
    safe_road_delay_mins = max(0, int(road_delay_mins))
    safe_extra_mins = max(0, int(extra_delay_mins))

    if normalized_mode == "metro":
        applied_congestion_mins = 0
        applied_delay_mins = 0
        applied_buffer_mins = METRO_WALK_BUFFER_MINS
    elif normalized_mode == "bike":
        applied_congestion_mins = round(safe_congestion_mins * 0.5)
        applied_delay_mins = round(safe_road_delay_mins * 0.5) + safe_extra_mins
        applied_buffer_mins = BIKE_PARKING_BUFFER_MINS
    else:
        applied_congestion_mins = safe_congestion_mins
        applied_delay_mins = safe_road_delay_mins + safe_extra_mins
        applied_buffer_mins = max(0, int(parking_buffer_mins))

    total_drive_mins = safe_base_mins + applied_congestion_mins + applied_delay_mins
    total_trip_mins = total_drive_mins + applied_buffer_mins

    breakdown = {
        "mode": normalized_mode,
        "distance_km": round(float(distance_km), 2),
        "base_drive_mins": safe_base_mins,
        "festive_penalty_mins": applied_congestion_mins,
        "live_delay_mins": applied_delay_mins,
        "total_drive_mins": total_drive_mins,
        "parking_buffer_mins": applied_buffer_mins,
        "total_trip_mins": total_trip_mins,
    }

    return breakdown


def _batch_participant_base_trips(participants_list, destination_loc):
    """Compute base travel durations & distances for all participants using geo_provider."""
    trips_by_idx = {}
    mode_groups = {"car": [], "bike": [], "metro": []}
    mode_keys = ["car", "bike", "metro"]
    current_mode = ""
    group_entries = []
    origins_payload = []
    matrix_res = {}
    rows = []
    entry_idx = 0

    default_source = get_traffic_source_tag()
    for i in range(len(participants_list)):
        trips_by_idx[i] = {
            "duration_mins": 0,
            "distance_km": 0.0,
            "traffic_source": default_source,
        }

    if destination_loc is None or len(participants_list) == 0:
        return trips_by_idx

    for i in range(len(participants_list)):
        current_mode = normalize_transport_mode(participants_list[i].get("mode", "car"))
        mode_groups[current_mode].append(
            {
                "idx": i,
                "origin": _resolve_participant_origin(participants_list[i]),
            }
        )

    for m in range(len(mode_keys)):
        current_mode = mode_keys[m]
        group_entries = mode_groups[current_mode]
        if not group_entries:
            continue

        origins_payload = []
        for k in range(len(group_entries)):
            origins_payload.append(group_entries[k]["origin"])

        matrix_res = calculate_travel_matrix(
            origins=origins_payload,
            destinations=[destination_loc],
            mode=current_mode,
        )
        matrix_source = matrix_res.get("traffic_source") or default_source
        rows = matrix_res.get("rows") or []
        for k in range(len(group_entries)):
            entry_idx = group_entries[k]["idx"]
            if k < len(rows) and len(rows[k]) > 0:
                cell_copy = dict(rows[k][0])
                cell_copy["traffic_source"] = matrix_source
                trips_by_idx[entry_idx] = cell_copy

    return trips_by_idx


def check_participant_constraints(
    participant_config,
    candidate_minutes,
    total_trip_mins,
):
    """Check earliest_leave and must_leave_by constraints against a candidate event time."""
    participant_name = ""
    earliest_leave_raw = ""
    must_leave_by_raw = ""
    earliest_leave_mins = 0
    must_leave_by_mins = 0
    required_leave_mins = 0
    dinner_end_mins = 0
    conflicts = []
    conflict_entry = {}

    participant_name = str(
        participant_config.get(
            "name", participant_config.get("label", participant_config.get("id", "Guest"))
        )
    )
    earliest_leave_raw = str(participant_config.get("earliest_leave") or "").strip()
    must_leave_by_raw = str(participant_config.get("must_leave_by") or "").strip()

    if earliest_leave_raw:
        earliest_leave_mins = parse_time_to_minutes(earliest_leave_raw)
        required_leave_mins = candidate_minutes - total_trip_mins
        if earliest_leave_mins > required_leave_mins:
            conflict_entry = {
                "type": "earliest_leave",
                "participant_name": participant_name,
                "message": (
                    f"{participant_name} leaves after "
                    f"{format_minutes_to_display(earliest_leave_mins)} "
                    f"(needs {format_minutes_to_display(required_leave_mins)})"
                ),
            }
            conflicts.append(conflict_entry)

    if must_leave_by_raw:
        must_leave_by_mins = parse_time_to_minutes(must_leave_by_raw)
        dinner_end_mins = candidate_minutes + DINNER_DURATION_MINS
        if dinner_end_mins > must_leave_by_mins:
            conflict_entry = {
                "type": "must_leave_by",
                "participant_name": participant_name,
                "message": (
                    f"{participant_name} must exit by "
                    f"{format_minutes_to_display(must_leave_by_mins)} "
                    f"(ends {format_minutes_to_display(dinner_end_mins)})"
                ),
            }
            conflicts.append(conflict_entry)

    return conflicts


def evaluate_candidate_timings(
    participants_list,
    participant_total_trips,
    selected_reservation_hhmm,
    custom_candidate_times=None,
):
    """Evaluate user-configured or default event timings for constraint conflicts."""
    raw_times = []
    candidate_times = []
    seen_times = {}
    evaluated_timings = []
    current_hhmm = ""
    candidate_minutes = 0
    trip_mins = 0
    participant_conflicts = []
    all_conflicts = []
    timing_entry = {}

    if custom_candidate_times is not None and len(custom_candidate_times) > 0:
        raw_times = list(custom_candidate_times)
    else:
        raw_times = list(DEFAULT_CANDIDATE_TIMINGS)

    if selected_reservation_hhmm:
        raw_times.append(selected_reservation_hhmm)

    for i in range(len(raw_times)):
        current_hhmm = format_minutes_to_hhmm(parse_time_to_minutes(raw_times[i]))
        if current_hhmm not in seen_times:
            seen_times[current_hhmm] = True
            candidate_times.append(current_hhmm)

    for i in range(len(candidate_times)):
        current_hhmm = candidate_times[i]
        candidate_minutes = parse_time_to_minutes(current_hhmm)
        all_conflicts = []

        for j in range(len(participants_list)):
            trip_mins = participant_total_trips.get(j, 0)
            participant_conflicts = check_participant_constraints(
                participant_config=participants_list[j],
                candidate_minutes=candidate_minutes,
                total_trip_mins=trip_mins,
            )
            for k in range(len(participant_conflicts)):
                all_conflicts.append(participant_conflicts[k])

        timing_entry = {
            "time_hhmm": current_hhmm,
            "time_display": format_minutes_to_display(candidate_minutes),
            "is_selected": bool(
                selected_reservation_hhmm and current_hhmm == selected_reservation_hhmm
            ),
            "has_conflicts": len(all_conflicts) > 0,
            "conflict_count": len(all_conflicts),
            "conflicts": all_conflicts,
        }
        evaluated_timings.append(timing_entry)

    return evaluated_timings


def compute_car_leave_window(
    car_config,
    venue_location,
    reservation_minutes,
    grace_period_mins,
    parking_buffer_mins,
    current_minutes,
    congestion_buffer_mins=0,
    live_delays=None,
    current_dt=None,
    event_dt=None,
    precomputed_trip=None,
):
    """Compute Leave-Now timing, arrival ETA, status, and constraints for one participant."""
    participant_id = ""
    participant_name = ""
    origin_loc = {}
    origin_label = ""
    dest_label = ""
    transport_mode = "car"
    earliest_leave_raw = ""
    must_leave_by_raw = ""
    is_host_flag = False
    extra_delay_mins = 0
    has_venue = False
    base_trip_cell = {}
    matrix_res = {}
    matrix_rows = []
    road_delay_mins = 0
    travel_breakdown = {}
    base_drive_mins = 0
    festive_penalty_mins = 0
    applied_spike_mins = 0
    total_drive_mins = 0
    applied_buffer_mins = 0
    total_trip_mins = 0
    distance_km = 0.0
    safe_grace_mins = 0
    minutes_until_reservation = 0
    minutes_until_grace_cutoff = 0
    leave_in_mins = 0
    latest_leave_in_mins = 0
    leave_by_minutes = 0
    latest_leave_by_minutes = 0
    estimated_arrival_minutes = 0
    grace_margin_mins = 0
    car_status = "ON_TRACK"
    leave_now_flag = False
    constraint_conflicts = []
    resolved_now_dt = None
    resolved_event_dt = None
    leave_by_dt = None
    latest_leave_by_dt = None
    estimated_arrival_dt = None
    grace_cutoff_dt = None
    leave_by_display = ""
    latest_leave_by_display = ""
    estimated_arrival_display = ""
    car_result = {}

    participant_id = str(car_config.get("id", car_config.get("car_id", "guest")))
    participant_name = str(
        car_config.get(
            "name",
            car_config.get("label", car_config.get("guest_name", participant_id)),
        )
    )
    origin_loc = _resolve_participant_origin(car_config)
    origin_label = origin_loc["label"]
    transport_mode = normalize_transport_mode(car_config.get("mode", "car"))
    earliest_leave_raw = str(car_config.get("earliest_leave") or "").strip()
    must_leave_by_raw = str(car_config.get("must_leave_by") or "").strip()
    is_host_flag = bool(car_config.get("is_host", False))
    extra_delay_mins = max(0, int(car_config.get("extra_delay_mins", 0)))

    has_venue = venue_location is not None
    dest_label = venue_location["label"] if has_venue else ""

    if has_venue:
        if precomputed_trip is not None:
            base_trip_cell = precomputed_trip
            trip_traffic_source = base_trip_cell.get("traffic_source") or get_traffic_source_tag()
        else:
            matrix_res = calculate_travel_matrix(
                origins=[origin_loc],
                destinations=[venue_location],
                mode=transport_mode,
            )
            matrix_rows = matrix_res.get("rows") or []
            trip_traffic_source = matrix_res.get("traffic_source") or get_traffic_source_tag()
            base_trip_cell = (
                matrix_rows[0][0]
                if len(matrix_rows) > 0 and len(matrix_rows[0]) > 0
                else {"duration_mins": 0, "distance_km": 0.0}
            )
        road_delay_mins = _lookup_live_delay_for_trip(
            origin_label, dest_label, live_delays or {}
        )
        travel_breakdown = compute_mode_travel_breakdown(
            base_duration_mins=base_trip_cell.get("duration_mins", 0),
            distance_km=base_trip_cell.get("distance_km", 0.0),
            transport_mode=transport_mode,
            parking_buffer_mins=parking_buffer_mins,
            congestion_buffer_mins=congestion_buffer_mins,
            road_delay_mins=road_delay_mins,
            extra_delay_mins=extra_delay_mins,
        )
    else:
        trip_traffic_source = get_traffic_source_tag()
        travel_breakdown = {
            "distance_km": 0.0,
            "base_drive_mins": 0,
            "festive_penalty_mins": 0,
            "live_delay_mins": 0,
            "total_drive_mins": 0,
            "parking_buffer_mins": 0,
            "total_trip_mins": 0,
        }

    distance_km = travel_breakdown["distance_km"]
    base_drive_mins = travel_breakdown["base_drive_mins"]
    festive_penalty_mins = travel_breakdown["festive_penalty_mins"]
    applied_spike_mins = travel_breakdown["live_delay_mins"]
    total_drive_mins = travel_breakdown["total_drive_mins"]
    applied_buffer_mins = travel_breakdown["parking_buffer_mins"]
    total_trip_mins = travel_breakdown["total_trip_mins"]
    safe_grace_mins = max(0, int(grace_period_mins))

    if current_dt is not None and event_dt is not None:
        resolved_now_dt = current_dt
        resolved_event_dt = event_dt
        grace_cutoff_dt = resolved_event_dt + timedelta(minutes=safe_grace_mins)
        minutes_until_reservation = int(
            (resolved_event_dt - resolved_now_dt).total_seconds() // 60
        )
        minutes_until_grace_cutoff = int(
            (grace_cutoff_dt - resolved_now_dt).total_seconds() // 60
        )
        leave_by_dt = resolved_event_dt - timedelta(minutes=total_trip_mins)
        latest_leave_by_dt = grace_cutoff_dt - timedelta(minutes=total_trip_mins)
        estimated_arrival_dt = resolved_now_dt + timedelta(minutes=total_trip_mins)

        leave_in_mins = minutes_until_reservation - total_trip_mins
        latest_leave_in_mins = minutes_until_grace_cutoff - total_trip_mins
        leave_by_minutes = (leave_by_dt.hour * 60) + leave_by_dt.minute
        estimated_arrival_minutes = (
            estimated_arrival_dt.hour * 60
        ) + estimated_arrival_dt.minute
        grace_margin_mins = int(
            (grace_cutoff_dt - estimated_arrival_dt).total_seconds() // 60
        )

        leave_by_display = format_datetime_display(leave_by_dt, resolved_now_dt)
        latest_leave_by_display = format_datetime_display(
            latest_leave_by_dt, resolved_now_dt
        )
        estimated_arrival_display = format_datetime_display(
            estimated_arrival_dt, resolved_now_dt
        )

        if not has_venue:
            car_status = "ON_TRACK"
        elif grace_margin_mins < 0:
            car_status = "MISSED_GRACE"
        elif estimated_arrival_dt > resolved_event_dt or grace_margin_mins <= 5:
            car_status = "AT_RISK"
        else:
            car_status = "ON_TRACK"
    else:
        if reservation_minutes is None:
            leave_in_mins = 0
            latest_leave_in_mins = 0
            leave_by_minutes = current_minutes
            latest_leave_by_minutes = current_minutes
            estimated_arrival_minutes = current_minutes + total_trip_mins
            grace_margin_mins = 0
            leave_by_display = "TBD"
            latest_leave_by_display = "TBD"
            estimated_arrival_display = format_minutes_to_display(
                estimated_arrival_minutes
            )
            car_status = "ON_TRACK"
        else:
            minutes_until_reservation = reservation_minutes - current_minutes
            minutes_until_grace_cutoff = (
                reservation_minutes + safe_grace_mins
            ) - current_minutes

            leave_in_mins = minutes_until_reservation - total_trip_mins
            latest_leave_in_mins = minutes_until_grace_cutoff - total_trip_mins
            leave_by_minutes = reservation_minutes - total_trip_mins
            latest_leave_by_minutes = (
                reservation_minutes + safe_grace_mins
            ) - total_trip_mins

            estimated_arrival_minutes = current_minutes + total_trip_mins
            grace_margin_mins = (
                reservation_minutes + safe_grace_mins
            ) - estimated_arrival_minutes

            leave_by_display = format_minutes_to_display(leave_by_minutes)
            latest_leave_by_display = format_minutes_to_display(latest_leave_by_minutes)
            estimated_arrival_display = format_minutes_to_display(
                estimated_arrival_minutes
            )

            if not has_venue:
                car_status = "ON_TRACK"
            elif grace_margin_mins < 0:
                car_status = "MISSED_GRACE"
            elif estimated_arrival_minutes > reservation_minutes or grace_margin_mins <= 5:
                car_status = "AT_RISK"
            else:
                car_status = "ON_TRACK"

    leave_now_flag = bool(
        has_venue and reservation_minutes is not None and leave_in_mins <= 5
    )

    if reservation_minutes is not None:
        constraint_conflicts = check_participant_constraints(
            participant_config=car_config,
            candidate_minutes=reservation_minutes,
            total_trip_mins=total_trip_mins,
        )

    car_result = {
        "id": participant_id,
        "car_id": participant_id,
        "name": participant_name,
        "label": participant_name,
        "origin": origin_loc,
        "origin_zone": origin_label,
        "mode": transport_mode,
        "is_host": is_host_flag,
        "earliest_leave": earliest_leave_raw,
        "earliest_leave_display": (
            format_minutes_to_display(parse_time_to_minutes(earliest_leave_raw))
            if earliest_leave_raw
            else ""
        ),
        "must_leave_by": must_leave_by_raw,
        "must_leave_by_display": (
            format_minutes_to_display(parse_time_to_minutes(must_leave_by_raw))
            if must_leave_by_raw
            else ""
        ),
        "constraint_conflicts": constraint_conflicts,
        "distance_km": distance_km,
        "base_drive_mins": base_drive_mins,
        "festive_penalty_mins": festive_penalty_mins,
        "live_delay_mins": applied_spike_mins,
        "total_drive_mins": total_drive_mins,
        "parking_buffer_mins": applied_buffer_mins,
        "total_trip_mins": total_trip_mins,
        "leave_in_mins": leave_in_mins,
        "latest_leave_in_mins": latest_leave_in_mins,
        "leave_by_hhmm": format_minutes_to_hhmm(leave_by_minutes),
        "leave_by_display": leave_by_display,
        "latest_leave_by_display": latest_leave_by_display,
        "estimated_arrival_hhmm": format_minutes_to_hhmm(estimated_arrival_minutes),
        "estimated_arrival_display": estimated_arrival_display,
        "grace_margin_mins": grace_margin_mins,
        "status": car_status,
        "leave_now": leave_now_flag,
        "traffic_source": trip_traffic_source,
    }

    return car_result


def evaluate_plan_sync(plan_data, current_time=None):
    """Evaluate all participants in a global room using real clock and geo matrix."""
    plan_id = ""
    occasion_name = "Dinner"
    preset = {}
    restaurant_name = ""
    venue_location = None
    venue_selected = False
    venue_label = ""
    event_datetime_raw = ""
    reservation_time_raw = ""
    time_selected = False
    reservation_hhmm = ""
    grace_period_mins = 15
    parking_buffer_mins = 10
    congestion_buffer_mins = 0
    current_dt = None
    event_dt = None
    grace_cutoff_dt = None
    reservation_minutes = None
    current_minutes = 0
    live_delays = {}
    participants_input = []
    precomputed_trips = {}
    participant_total_trips = {}
    evaluated_participants = []
    worst_status_rank = 0
    overall_status = "ON_TRACK"
    bottleneck_car_label = ""
    bottleneck_zone = ""
    max_total_trip_mins = 0
    min_grace_margin_mins = 0
    min_leave_in_mins = 0
    minutes_to_reservation = 0
    minutes_to_grace_cutoff = 0
    current_entry = {}
    current_rank = 0
    custom_timings = []
    candidate_timings = []
    suggestions_list = []
    evaluated_plan = {}

    plan_id = str(plan_data.get("plan_id", ""))
    occasion_name = str(plan_data.get("occasion") or "Dinner")
    preset = get_occasion_preset(occasion_name)

    restaurant_name = str(
        plan_data.get("venue_name") or plan_data.get("restaurant_name") or ""
    ).strip()
    venue_location = _resolve_venue_location(plan_data)
    venue_selected = venue_location is not None
    venue_label = venue_location["label"] if venue_selected else ""

    grace_period_mins = max(
        0, int(plan_data.get("grace_period_mins", preset["grace_period_mins"]))
    )
    parking_buffer_mins = max(0, int(plan_data.get("parking_buffer_mins", 10)))
    congestion_buffer_mins = max(
        0, int(plan_data.get("congestion_buffer_mins", preset["congestion_buffer_mins"]))
    )

    if current_time is not None:
        current_dt = parse_datetime_with_base(current_time)
    elif plan_data.get("reference_time"):
        current_dt = parse_datetime_with_base(str(plan_data.get("reference_time")))
    else:
        current_dt = datetime.now().replace(second=0, microsecond=0)

    current_minutes = (current_dt.hour * 60) + current_dt.minute

    event_datetime_raw = str(plan_data.get("event_datetime") or "").strip()
    reservation_time_raw = str(plan_data.get("reservation_time") or "").strip()

    if event_datetime_raw:
        event_dt = parse_datetime_with_base(
            event_datetime_raw, base_date=current_dt.date()
        )
        time_selected = True
    elif reservation_time_raw:
        event_dt = parse_datetime_with_base(
            reservation_time_raw, base_date=current_dt.date()
        )
        time_selected = True

    if time_selected and event_dt is not None:
        reservation_minutes = (event_dt.hour * 60) + event_dt.minute
        reservation_hhmm = format_minutes_to_hhmm(reservation_minutes)
        grace_cutoff_dt = event_dt + timedelta(minutes=grace_period_mins)
        minutes_to_reservation = int((event_dt - current_dt).total_seconds() // 60)
        minutes_to_grace_cutoff = int(
            (grace_cutoff_dt - current_dt).total_seconds() // 60
        )

    live_delays = plan_data.get("live_delays") or {}
    participants_input = list(
        plan_data.get("participants") or plan_data.get("cars") or []
    )

    precomputed_trips = _batch_participant_base_trips(
        participants_input, venue_location
    )

    for i in range(len(participants_input)):
        current_entry = compute_car_leave_window(
            car_config=participants_input[i],
            venue_location=venue_location,
            reservation_minutes=reservation_minutes,
            grace_period_mins=grace_period_mins,
            parking_buffer_mins=parking_buffer_mins,
            current_minutes=current_minutes,
            congestion_buffer_mins=congestion_buffer_mins,
            live_delays=live_delays,
            current_dt=current_dt,
            event_dt=event_dt,
            precomputed_trip=precomputed_trips.get(i),
        )
        evaluated_participants.append(current_entry)
        participant_total_trips[i] = current_entry["total_trip_mins"]

        current_rank = STATUS_RANK_MAP.get(current_entry["status"], 0)
        if current_rank > worst_status_rank:
            worst_status_rank = current_rank
            overall_status = current_entry["status"]

        if i == 0:
            max_total_trip_mins = current_entry["total_trip_mins"]
            min_grace_margin_mins = current_entry["grace_margin_mins"]
            min_leave_in_mins = current_entry["leave_in_mins"]
            bottleneck_car_label = current_entry["name"]
            bottleneck_zone = current_entry["origin_zone"]
        else:
            max_total_trip_mins = max(
                max_total_trip_mins, current_entry["total_trip_mins"]
            )
            min_grace_margin_mins = min(
                min_grace_margin_mins, current_entry["grace_margin_mins"]
            )
            min_leave_in_mins = min(min_leave_in_mins, current_entry["leave_in_mins"])
            if current_entry["total_trip_mins"] >= max_total_trip_mins:
                bottleneck_car_label = current_entry["name"]
                bottleneck_zone = current_entry["origin_zone"]

    custom_timings = list(plan_data.get("candidate_times") or [])
    candidate_timings = evaluate_candidate_timings(
        participants_list=participants_input,
        participant_total_trips=participant_total_trips,
        selected_reservation_hhmm=reservation_hhmm,
        custom_candidate_times=custom_timings,
    )

    suggestions_list = list(plan_data.get("suggestions") or [])

    plan_traffic_source = (
        "live_aws"
        if any(p.get("traffic_source") == "live_aws" for p in evaluated_participants)
        else (
            evaluated_participants[0].get("traffic_source")
            if evaluated_participants
            else get_traffic_source_tag()
        )
    )

    evaluated_plan = {
        "plan_id": plan_id,
        "occasion": occasion_name,
        "room_notes": str(plan_data.get("room_notes") or ""),
        "notes": list(plan_data.get("notes") or []),
        "traffic_source": plan_traffic_source,
        "is_locked": bool(plan_data.get("is_locked", False)),
        "needs_review": bool(plan_data.get("needs_review", False)),
        "venue_selected": venue_selected,
        "time_selected": time_selected,
        "venue_name": restaurant_name,
        "venue_location": venue_location,
        "venue_zone": venue_label,
        "restaurant_name": restaurant_name,
        "restaurant_zone": venue_label,
        "event_datetime": (
            event_dt.strftime("%Y-%m-%dT%H:%M") if event_dt is not None else ""
        ),
        "reservation_time": reservation_hhmm,
        "reservation_time_display": (
            format_datetime_display(event_dt, current_dt)
            if event_dt is not None
            else "Decide together later"
        ),
        "grace_cutoff_hhmm": (
            format_minutes_to_hhmm(
                (grace_cutoff_dt.hour * 60) + grace_cutoff_dt.minute
            )
            if grace_cutoff_dt is not None
            else ""
        ),
        "grace_cutoff_display": (
            format_datetime_display(grace_cutoff_dt, current_dt)
            if grace_cutoff_dt is not None
            else "TBD"
        ),
        "reference_time": current_dt.strftime("%Y-%m-%dT%H:%M"),
        "reference_time_display": format_minutes_to_display(current_minutes),
        "grace_period_mins": grace_period_mins,
        "parking_buffer_mins": parking_buffer_mins,
        "congestion_buffer_mins": congestion_buffer_mins,
        "minutes_to_reservation": minutes_to_reservation,
        "minutes_to_grace_cutoff": minutes_to_grace_cutoff,
        "overall_status": overall_status,
        "bottleneck_car": bottleneck_car_label,
        "bottleneck_zone": bottleneck_zone,
        "max_total_trip_mins": max_total_trip_mins,
        "min_grace_margin_mins": min_grace_margin_mins,
        "min_leave_in_mins": min_leave_in_mins,
        "live_delays": dict(live_delays),
        "live_delay_notes": dict(plan_data.get("live_delay_notes") or {}),
        "candidate_times": [t["time_hhmm"] for t in candidate_timings],
        "candidate_timings": candidate_timings,
        "suggestions": suggestions_list,
        "participants": evaluated_participants,
        "cars": evaluated_participants,
        "ttl": plan_data.get("ttl"),
    }

    return evaluated_plan
