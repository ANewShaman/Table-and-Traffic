"""Global Minimax Meet-Up Fairness scorer using geographic centroid & travel matrix."""

from backend.core.geo_provider import (
    _is_valid_area_name,
    calculate_travel_matrix,
    find_candidate_spots,
    get_traffic_source_tag,
    normalize_location,
)
from backend.core.sync_engine import (
    _lookup_live_delay_for_trip,
    compute_mode_travel_breakdown,
    normalize_transport_mode,
)
from backend.data.presets import get_occasion_preset


def compute_geographic_centroid(locations_list):
    """Compute the geographic centroid { label, lat, lng } of participant coordinates."""
    lat_sum = 0.0
    lng_sum = 0.0
    count = 0
    centroid = {}

    if not locations_list:
        raise ValueError("At least one coordinate is required to compute a centroid.")

    count = len(locations_list)
    for i in range(count):
        lat_sum = lat_sum + float(locations_list[i]["lat"])
        lng_sum = lng_sum + float(locations_list[i]["lng"])

    centroid = {
        "label": "Group Midpoint (Centroid)",
        "lat": round(lat_sum / count, 6),
        "lng": round(lng_sum / count, 6),
    }
    return centroid


def _dedupe_candidate_spots(candidate_list):
    """Deduplicate candidate locations by name and rounded coordinates (keeping suggestions)."""
    deduped = []
    seen_coords = {}
    seen_names = {}
    current_spot = {}
    coord_key = ""

    for i in range(len(candidate_list)):
        current_spot = candidate_list[i]
        loc = current_spot["location"]
        name_key = str(current_spot["name"]).strip().lower()
        if current_spot["kind"] == "suggestion":
            coord_key = f"sug:{round(loc['lat'], 4)}:{round(loc['lng'], 4)}:{name_key}"
        else:
            coord_key = f"pt:{round(loc['lat'], 3)}:{round(loc['lng'], 3)}"
        if coord_key not in seen_coords and (
            current_spot["kind"] == "suggestion" or name_key not in seen_names
        ):
            seen_coords[coord_key] = True
            seen_names[name_key] = True
            deduped.append(current_spot)

    return deduped


def score_candidate_spots(
    participants,
    suggestions=None,
    extra_candidates=None,
    live_delays=None,
    occasion=None,
    parking_buffer_mins=10,
):
    """Evaluate centroid, guest hubs, and custom venue spots via minimax travel time."""
    participant_entries = []
    origin_locations = []
    centroid_loc = {}
    candidate_spots = []
    active_delays = {}
    preset = {}
    congestion_buffer_mins = 0
    current_item = {}
    loc_obj = {}
    mode_groups = {"car": [], "bike": [], "metro": []}
    mode_keys = ["car", "bike", "metro"]
    dest_locations = []
    matrix_by_mode = {}
    raw_rankings = []
    sorted_rankings = []
    candidate_spot = {}
    candidate_loc = {}
    guest_total_times = []
    guest_distances = []
    guest_breakdown = []
    total_travel_mins = 0
    total_distance_km = 0.0
    worst_case_travel_mins = 0
    average_travel_mins = 0.0
    max_distance_km = 0.0
    mode_matrix = []
    mode_row_idx = 0
    cell = {}
    road_delay_mins = 0
    trip_breakdown = {}
    swap_idx = 0
    temp_entry = {}
    recommended_spot = {}
    fairness_report = {}

    if not participants or len(participants) < 1 or len(participants) > 12:
        raise ValueError("Between 1 and 12 participants are required for fairness scoring.")

    for i in range(len(participants)):
        current_item = participants[i]
        raw_origin = current_item.get("origin") or {
            "label": current_item.get("origin_zone") or current_item.get("label") or f"Guest {i + 1}",
            "lat": current_item.get("lat"),
            "lng": current_item.get("lng"),
        }
        loc_obj = normalize_location(raw_origin)
        mode_name = normalize_transport_mode(current_item.get("mode", "car"))
        participant_entries.append(
            {
                "name": str(current_item.get("name") or f"Guest {i + 1}"),
                "origin": loc_obj,
                "mode": mode_name,
                "group_pos": len(mode_groups[mode_name]),
            }
        )
        origin_locations.append(loc_obj)
        mode_groups[mode_name].append(loc_obj)

    centroid_loc = compute_geographic_centroid(origin_locations)

    nearby_spots = find_candidate_spots(
        centroid_loc["lat"], centroid_loc["lng"], limit=6
    )
    for spot in nearby_spots:
        spot_name = str(spot.get("title") or spot.get("label") or "").strip()
        if not _is_valid_area_name(spot_name, city_name=spot.get("subtitle", "")):
            continue
        spot_loc = normalize_location(
            {
                "label": spot_name,
                "lat": spot["lat"],
                "lng": spot["lng"],
            }
        )
        candidate_spots.append(
            {
                "name": spot_name,
                "kind": "nearby_area",
                "location": spot_loc,
            }
        )

    if suggestions:
        for i in range(len(suggestions)):
            current_item = suggestions[i]
            raw_loc = current_item.get("location") or current_item.get("venue_location")
            if isinstance(raw_loc, dict) and raw_loc.get("lat") is not None and raw_loc.get("lng") is not None:
                loc_obj = normalize_location(raw_loc)
                sug_name = str(current_item.get("venue_name") or loc_obj["label"]).strip()
                if sug_name:
                    candidate_spots.append(
                        {
                            "name": sug_name,
                            "kind": "suggestion",
                            "location": loc_obj,
                        }
                    )

    if extra_candidates:
        for i in range(len(extra_candidates)):
            loc_obj = normalize_location(extra_candidates[i])
            if not _is_valid_area_name(loc_obj["label"]):
                continue
            candidate_spots.append(
                {
                    "name": loc_obj["label"],
                    "kind": "candidate",
                    "location": loc_obj,
                }
            )

    candidate_spots = _dedupe_candidate_spots(candidate_spots)

    if not candidate_spots:
        return {
            "centroid": centroid_loc,
            "recommended_name": "",
            "recommended_location": None,
            "traffic_source": get_traffic_source_tag(),
            "is_fallback": True,
            "fallback_reason": (
                "No suitable local neighbourhoods were found near the group search area. "
                "Add a custom spot in Custom Suggestions or verify location search."
            ),
            "rankings": [],
        }

    for i in range(len(candidate_spots)):
        dest_locations.append(candidate_spots[i]["location"])

    matrix_sources = []
    fallback_reasons = []
    for m in range(len(mode_keys)):
        mode_name = mode_keys[m]
        if mode_groups[mode_name]:
            matrix_res = calculate_travel_matrix(
                origins=mode_groups[mode_name],
                destinations=dest_locations,
                mode=mode_name,
            )
            matrix_by_mode[mode_name] = matrix_res.get("rows") or []
            if matrix_res.get("traffic_source"):
                matrix_sources.append(matrix_res["traffic_source"])
            if matrix_res.get("is_fallback"):
                reason_text = str(matrix_res.get("fallback_reason") or "").strip()
                if reason_text and reason_text not in fallback_reasons:
                    fallback_reasons.append(reason_text)

    is_routing_fallback = len(fallback_reasons) > 0

    active_delays = live_delays or {}
    preset = get_occasion_preset(occasion)
    congestion_buffer_mins = max(0, int(preset.get("congestion_buffer_mins", 0)))

    for j in range(len(candidate_spots)):
        candidate_spot = candidate_spots[j]
        candidate_loc = candidate_spot["location"]
        guest_total_times = []
        guest_distances = []
        guest_breakdown = []
        total_travel_mins = 0
        total_distance_km = 0.0

        for i in range(len(participant_entries)):
            p_entry = participant_entries[i]
            mode_name = p_entry["mode"]
            mode_matrix = matrix_by_mode.get(mode_name, [])
            mode_row_idx = p_entry["group_pos"]
            cell = (
                mode_matrix[mode_row_idx][j]
                if mode_row_idx < len(mode_matrix) and j < len(mode_matrix[mode_row_idx])
                else {"duration_mins": 0, "distance_km": 0.0}
            )
            road_delay_mins = _lookup_live_delay_for_trip(
                p_entry["origin"]["label"], candidate_loc["label"], active_delays
            )
            trip_breakdown = compute_mode_travel_breakdown(
                base_duration_mins=cell.get("duration_mins", 0),
                distance_km=cell.get("distance_km", 0.0),
                transport_mode=mode_name,
                parking_buffer_mins=parking_buffer_mins,
                congestion_buffer_mins=congestion_buffer_mins,
                road_delay_mins=road_delay_mins,
            )

            guest_total_times.append(trip_breakdown["total_trip_mins"])
            guest_distances.append(trip_breakdown["distance_km"])
            total_travel_mins = total_travel_mins + trip_breakdown["total_trip_mins"]
            total_distance_km = total_distance_km + trip_breakdown["distance_km"]
            guest_breakdown.append(
                {
                    "name": p_entry["name"],
                    "origin_label": p_entry["origin"]["label"],
                    "mode": mode_name,
                    "travel_mins": trip_breakdown["total_trip_mins"],
                    "distance_km": trip_breakdown["distance_km"],
                }
            )

        worst_case_travel_mins = max(guest_total_times)
        average_travel_mins = round(total_travel_mins / len(participant_entries), 1)
        max_distance_km = round(max(guest_distances), 2)

        raw_rankings.append(
            {
                "name": candidate_spot["name"],
                "kind": candidate_spot["kind"],
                "location": candidate_loc,
                "worst_case_travel_mins": worst_case_travel_mins,
                "average_travel_mins": average_travel_mins,
                "max_distance_km": max_distance_km,
                "fairness_score_mins": worst_case_travel_mins,
                "guest_breakdown": guest_breakdown,
                "rank": 0,
                "is_recommended": False,
            }
        )

    sorted_rankings = list(raw_rankings)
    for i in range(len(sorted_rankings)):
        swap_idx = i
        for j in range(i + 1, len(sorted_rankings)):
            if (
                sorted_rankings[j]["fairness_score_mins"],
                sorted_rankings[j]["average_travel_mins"],
                sorted_rankings[j]["max_distance_km"],
                sorted_rankings[j]["name"],
            ) < (
                sorted_rankings[swap_idx]["fairness_score_mins"],
                sorted_rankings[swap_idx]["average_travel_mins"],
                sorted_rankings[swap_idx]["max_distance_km"],
                sorted_rankings[swap_idx]["name"],
            ):
                swap_idx = j
        if swap_idx != i:
            temp_entry = sorted_rankings[i]
            sorted_rankings[i] = sorted_rankings[swap_idx]
            sorted_rankings[swap_idx] = temp_entry

    for i in range(len(sorted_rankings)):
        sorted_rankings[i]["rank"] = i + 1
        sorted_rankings[i]["is_recommended"] = i == 0 and not is_routing_fallback
        sorted_rankings[i]["is_fallback_estimate"] = is_routing_fallback

    recommended_spot = sorted_rankings[0]

    if "fallback_estimate" in matrix_sources:
        traffic_source = "fallback_estimate"
    elif "live_aws" in matrix_sources:
        traffic_source = "live_aws"
    elif matrix_sources:
        traffic_source = matrix_sources[0]
    else:
        traffic_source = get_traffic_source_tag()

    fallback_reason = "; ".join(fallback_reasons) if is_routing_fallback else ""

    fairness_report = {
        "centroid": centroid_loc,
        "recommended_name": "" if is_routing_fallback else recommended_spot["name"],
        "recommended_location": None if is_routing_fallback else recommended_spot["location"],
        "traffic_source": traffic_source,
        "is_fallback": is_routing_fallback,
        "fallback_reason": fallback_reason,
        "rankings": sorted_rankings,
    }

    return fairness_report
