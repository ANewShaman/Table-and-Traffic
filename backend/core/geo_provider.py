"""Pluggable global geocoding and travel-matrix provider (Amazon Location or OpenStreetMap)."""

import json
import logging
import math
import os
import re
import time
import urllib.parse
import urllib.request

try:
    import boto3
except ImportError:
    boto3 = None

logger = logging.getLogger("table_traffic_sync.geo")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)

OSM_USER_AGENT = "TableTrafficSync/1.0 (https://tabletrafficsync.local; contact@tabletrafficsync.local)"
PHOTON_SEARCH_URL = "https://photon.komoot.io/api/"
PHOTON_REVERSE_URL = "https://photon.komoot.io/reverse"
OSRM_TABLE_URL = "https://router.project-osrm.org/table/v1/driving"

CACHE_TTL_SECONDS = 600
EMPTY_CACHE_TTL_SECONDS = 15
_PLACE_SEARCH_CACHE = {}
_REVERSE_GEOCODE_CACHE = {}
_CANDIDATE_SPOTS_CACHE = {}
_MATRIX_CACHE = {}

EARTH_RADIUS_KM = 6371.0
URBAN_ROAD_WINDING_FACTOR = 1.32
_RAW_COORD_RE = re.compile(r"^\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?\s*$")
_AREA_OSM_TAGS = (
    "place:suburb",
    "place:neighbourhood",
    "place:quarter",
    "place:locality",
)
_AREA_OSM_VALUES = frozenset(
    {"suburb", "neighbourhood", "quarter", "locality", "district", "borough"}
)
_AWS_STRICT_AREA_PLACE_TYPES = frozenset(
    {"District", "SubDistrict", "Block", "SubBlock"}
)
_AWS_AREA_PLACE_TYPES = frozenset(
    {"District", "SubDistrict", "Block", "SubBlock", "Locality"}
)
_AWS_EXCLUDED_PLACE_TYPES = frozenset(
    {
        "PointOfInterest",
        "PointAddress",
        "InterpolatedAddress",
        "SecondaryAddress",
        "InferredSecondaryAddress",
        "Street",
        "Intersection",
        "PostalCode",
        "Country",
        "Region",
        "SubRegion",
    }
)
_ADMIN_JUNK_TOKENS = frozenset(
    {
        "tot",
        "total",
        "agglomeration",
        "municipal",
        "municipality",
        "metropolitan",
        "corporation",
        "census",
    }
)
_CITY_QUALIFIER_SUFFIXES = frozenset(
    {"tot", "total", "city", "urban", "rural", "metro", "north", "south", "east", "west", "central"}
)
_JUNK_EXACT_NAMES = frozenset(
    {
        "restaurant",
        "cafe",
        "café",
        "hotel",
        "motel",
        "hostel",
        "bar",
        "pub",
        "bistro",
        "bakery",
        "coffee",
        "coffee shop",
        "tea",
        "diner",
        "lounge",
        "eatery",
        "resort",
        "inn",
        "lodge",
        "unnamed",
        "unknown",
        "current location",
        "centroid",
        "group midpoint (centroid)",
    }
)
_JUNK_WORD_TOKENS = frozenset(
    {
        "restaurant",
        "cafe",
        "café",
        "hotel",
        "motel",
        "hostel",
        "bistro",
        "coffee",
        "diner",
        "eatery",
    }
)
_GRID_OFFSETS_DEG = (
    (0.0, 0.0),
    (0.025, 0.0),
    (-0.025, 0.0),
    (0.0, 0.025),
    (0.0, -0.025),
    (0.02, 0.02),
    (-0.02, -0.02),
)


def _http_get_json(url, headers=None, timeout=6):
    """Fetch JSON over HTTP GET (isolated for clean mocking in tests)."""
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw_bytes = resp.read()
    parsed = json.loads(raw_bytes.decode("utf-8"))
    return parsed


def _has_aws_credentials():
    """Return True when explicit AWS credentials or Lambda execution env are present."""
    has_env_keys = bool(
        os.environ.get("AWS_ACCESS_KEY_ID") and os.environ.get("AWS_SECRET_ACCESS_KEY")
    )
    has_lambda_env = bool(os.environ.get("AWS_EXECUTION_ENV"))
    has_profile = bool(os.environ.get("AWS_PROFILE"))
    return has_env_keys or has_lambda_env or has_profile


def get_active_geo_provider():
    """Resolve active geo provider ('aws' or 'osm') from GEO_PROVIDER and credentials."""
    configured = str(os.environ.get("GEO_PROVIDER", "")).strip().lower()
    active_provider = "osm"

    if configured == "osm":
        active_provider = "osm"
    elif configured == "aws":
        if boto3 is not None and _has_aws_credentials():
            active_provider = "aws"
        else:
            logger.warning(
                "GEO_PROVIDER=aws requested without boto3/credentials; using OpenStreetMap (Local)."
            )
            active_provider = "osm"
    elif boto3 is not None and os.environ.get("AWS_EXECUTION_ENV"):
        active_provider = "aws"
    else:
        active_provider = "osm"

    return active_provider


def get_geo_provider_label():
    """Return human-readable badge label for the active geo provider."""
    provider = get_active_geo_provider()
    label = "Amazon Location" if provider == "aws" else "OpenStreetMap (Local)"
    return label


def get_traffic_source_tag():
    """Return backend ETA traffic source tag ('live_aws' or 'estimated_osm')."""
    return "live_aws" if get_active_geo_provider() == "aws" else "estimated_osm"


def normalize_location(raw_location):
    """Normalize a { label, lat, lng } location object and validate coordinates."""
    label = ""
    lat_val = 0.0
    lng_val = 0.0
    normalized = {}

    if not isinstance(raw_location, dict):
        raise ValueError("Location must be an object with label, lat, and lng.")

    label = str(
        raw_location.get("label")
        or raw_location.get("name")
        or raw_location.get("address")
        or ""
    ).strip()
    if not label:
        raise ValueError("Location label cannot be empty.")

    if raw_location.get("lat") is None or raw_location.get("lng") is None:
        raise ValueError(f"Coordinates (lat, lng) are required for '{label}'.")

    lat_val = float(raw_location["lat"])
    lng_val = float(raw_location["lng"])
    if lat_val < -90.0 or lat_val > 90.0 or lng_val < -180.0 or lng_val > 180.0:
        raise ValueError(f"Coordinates out of range for '{label}'.")

    normalized = {
        "label": label,
        "lat": round(lat_val, 6),
        "lng": round(lng_val, 6),
    }
    return normalized


def haversine_distance_km(lat_a, lng_a, lat_b, lng_b):
    """Compute great-circle distance in kilometers between two coordinates."""
    rad_lat_a = 0.0
    rad_lat_b = 0.0
    delta_lat = 0.0
    delta_lng = 0.0
    sin_lat = 0.0
    sin_lng = 0.0
    a_val = 0.0
    c_val = 0.0
    distance_km = 0.0

    rad_lat_a = math.radians(float(lat_a))
    rad_lat_b = math.radians(float(lat_b))
    delta_lat = math.radians(float(lat_b) - float(lat_a))
    delta_lng = math.radians(float(lng_b) - float(lng_a))

    sin_lat = math.sin(delta_lat / 2.0)
    sin_lng = math.sin(delta_lng / 2.0)
    a_val = (sin_lat * sin_lat) + (
        math.cos(rad_lat_a) * math.cos(rad_lat_b) * sin_lng * sin_lng
    )
    c_val = 2.0 * math.atan2(math.sqrt(a_val), math.sqrt(max(0.0, 1.0 - a_val)))
    distance_km = EARTH_RADIUS_KM * c_val

    return distance_km


def _estimate_pair_haversine(origin_loc, dest_loc, mode_name):
    """Fallback Haversine + urban road-factor travel estimate for any city."""
    air_km = 0.0
    road_km = 0.0
    duration_mins = 5
    cell = {}

    air_km = haversine_distance_km(
        origin_loc["lat"], origin_loc["lng"], dest_loc["lat"], dest_loc["lng"]
    )
    if air_km < 0.05:
        road_km = 0.2
        duration_mins = 4 if mode_name != "metro" else 3
    elif mode_name == "metro":
        road_km = round(max(0.4, air_km * 1.12), 2)
        # Rapid rail average ~34 km/h + 3 min headway wait
        duration_mins = max(4, round((road_km / 34.0) * 60.0) + 3)
    elif mode_name == "bike":
        road_km = round(max(0.3, air_km * URBAN_ROAD_WINDING_FACTOR), 2)
        # Two-wheeler filtering average ~29 km/h + 3 min signals
        duration_mins = max(4, round((road_km / 29.0) * 60.0) + 3)
    else:
        road_km = round(max(0.3, air_km * URBAN_ROAD_WINDING_FACTOR), 2)
        # Car urban evening average ~23 km/h + 4 min intersections
        duration_mins = max(5, round((road_km / 23.0) * 60.0) + 4)

    cell = {
        "duration_mins": int(duration_mins),
        "distance_km": round(float(road_km), 2),
    }
    return cell


def _format_aws_place_items(items, fallback_query=""):
    """Normalize AWS geo-places ResultItems into [{ title, subtitle, label, lat, lng }]."""
    results = []
    for item in items or []:
        position = item.get("Position") or []
        if len(position) < 2:
            continue
        raw_title = str(item.get("Title") or "").strip()
        addr_label = str(item.get("Address", {}).get("Label") or "").strip()
        title_text = raw_title or addr_label or str(fallback_query or "").strip()
        if not title_text:
            continue
        label_text = addr_label or title_text
        if addr_label and raw_title and addr_label.lower().startswith(raw_title.lower() + ","):
            subtitle_text = addr_label[len(raw_title) + 1 :].strip()
        elif addr_label and addr_label.lower() != title_text.lower():
            subtitle_text = addr_label
        else:
            subtitle_text = ""
        results.append(
            {
                "title": title_text,
                "subtitle": subtitle_text,
                "label": label_text,
                "lat": round(float(position[1]), 6),
                "lng": round(float(position[0]), 6),
            }
        )
    return results


def _search_places_aws(query, limit=5, lat=None, lng=None):
    """Search global places using Amazon Location Service geo-places."""
    region_name = os.environ.get(
        "AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "ap-south-1")
    )
    bias_lat = 12.9716 if lat is None else float(lat)
    bias_lng = 77.5946 if lng is None else float(lng)
    client = boto3.client("geo-places", region_name=region_name)
    response = client.search_text(
        QueryText=query,
        MaxResults=limit,
        BiasPosition=[bias_lng, bias_lat],
    )
    return _format_aws_place_items(response.get("ResultItems", []), fallback_query=query)


def _format_photon_feature(feature, fallback_label=""):
    """Normalize a Photon GeoJSON feature into { title, subtitle, label, lat, lng }."""
    if not isinstance(feature, dict):
        return None
    geometry = feature.get("geometry") or {}
    coords = geometry.get("coordinates") or []
    if len(coords) < 2:
        return None

    lng_val = round(float(coords[0]), 6)
    lat_val = round(float(coords[1]), 6)
    props = feature.get("properties") or {}

    name = str(props.get("name") or "").strip()
    housenumber = str(props.get("housenumber") or "").strip()
    street = str(props.get("street") or "").strip()
    street_line = " ".join(part for part in (housenumber, street) if part).strip()
    area = str(
        props.get("district") or props.get("locality") or props.get("suburb") or ""
    ).strip()
    city = str(
        props.get("city")
        or props.get("town")
        or props.get("village")
        or props.get("county")
        or ""
    ).strip()
    state = str(props.get("state") or "").strip()
    country = str(props.get("country") or "").strip()

    title = (
        name
        or street_line
        or area
        or city
        or str(fallback_label or "").strip()
        or f"{lat_val:.4f}, {lng_val:.4f}"
    )

    seen_lower = {title.lower()}
    sub_parts = []
    for candidate in (street_line, area, city, state, country):
        if not candidate:
            continue
        low = candidate.lower()
        if low in seen_lower:
            continue
        seen_lower.add(low)
        sub_parts.append(candidate)
        if len(sub_parts) >= 3:
            break

    subtitle = ", ".join(sub_parts)
    label = f"{title}, {subtitle}" if subtitle else title

    return {
        "title": title,
        "subtitle": subtitle,
        "label": label,
        "lat": lat_val,
        "lng": lng_val,
    }


def _parse_optional_bias(lat, lng):
    """Return validated (lat, lng) floats when both are present and valid, else (None, None)."""
    if lat is None or lng is None or str(lat).strip() == "" or str(lng).strip() == "":
        return None, None
    try:
        lat_val = float(lat)
        lng_val = float(lng)
    except (TypeError, ValueError):
        return None, None
    if lat_val < -90.0 or lat_val > 90.0 or lng_val < -180.0 or lng_val > 180.0:
        return None, None
    return lat_val, lng_val


def _search_places_osm(query, limit, lat=None, lng=None):
    """Search global places using Photon (Komoot OpenStreetMap) with optional lat/lon bias."""
    params = {
        "q": query,
        "limit": str(limit),
    }
    if lat is not None and lng is not None:
        params["lat"] = f"{lat:.6f}"
        params["lon"] = f"{lng:.6f}"

    encoded_q = urllib.parse.urlencode(params)
    url = f"{PHOTON_SEARCH_URL}?{encoded_q}"
    raw_payload = _http_get_json(url, headers={"User-Agent": OSM_USER_AGENT}, timeout=8)
    features = raw_payload.get("features") or [] if isinstance(raw_payload, dict) else []

    results = []
    for feature in features:
        formatted = _format_photon_feature(feature, fallback_label=query)
        if formatted:
            results.append(formatted)
        if len(results) >= limit:
            break

    return results


def search_places(query, limit=5, lat=None, lng=None):
    """Return [{ title, subtitle, label, lat, lng }] for streets, cafés, and areas worldwide."""
    cleaned_query = str(query or "").strip()
    if len(cleaned_query) < 2:
        return []

    safe_limit = max(1, min(10, int(limit)))
    bias_lat, bias_lng = _parse_optional_bias(lat, lng)
    bias_key = f"{round(bias_lat, 3)},{round(bias_lng, 3)}" if bias_lat is not None else "global"
    provider = get_active_geo_provider()
    cache_key = f"{provider}:{safe_limit}:{bias_key}:{cleaned_query.lower()}"
    now_ts = time.time()

    cached_entry = _PLACE_SEARCH_CACHE.get(cache_key)
    if cached_entry:
        ttl_limit = (
            CACHE_TTL_SECONDS
            if len(cached_entry["results"]) > 0
            else EMPTY_CACHE_TTL_SECONDS
        )
        if (now_ts - cached_entry["ts"]) < ttl_limit:
            return list(cached_entry["results"])

    results = []
    try:
        if provider == "aws":
            results = _search_places_aws(
                cleaned_query, safe_limit, lat=bias_lat, lng=bias_lng
            )
        else:
            results = _search_places_osm(
                cleaned_query, safe_limit, lat=bias_lat, lng=bias_lng
            )
        _PLACE_SEARCH_CACHE[cache_key] = {
            "ts": now_ts,
            "results": list(results),
        }
    except Exception as exc:
        logger.warning("Place search via %s failed (%s).", provider, str(exc))
        results = []

    return results


def _reverse_geocode_aws(lat_val, lng_val):
    """Reverse geocode coordinates via Amazon Location Service geo-places."""
    region_name = os.environ.get(
        "AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "ap-south-1")
    )
    client = boto3.client("geo-places", region_name=region_name)
    response = client.reverse_geocode(QueryPosition=[lng_val, lat_val], MaxResults=1)
    formatted = _format_aws_place_items(response.get("ResultItems") or [])
    if not formatted:
        return None
    item = formatted[0]
    item["lat"] = round(lat_val, 6)
    item["lng"] = round(lng_val, 6)
    return item


def _reverse_geocode_osm(lat_val, lng_val):
    """Reverse geocode coordinates via Photon (Komoot OpenStreetMap)."""
    encoded_q = urllib.parse.urlencode(
        {"lat": f"{lat_val:.6f}", "lon": f"{lng_val:.6f}", "limit": "1"}
    )
    url = f"{PHOTON_REVERSE_URL}?{encoded_q}"
    raw_payload = _http_get_json(url, headers={"User-Agent": OSM_USER_AGENT}, timeout=8)
    features = raw_payload.get("features") or [] if isinstance(raw_payload, dict) else []
    if not features:
        return None
    return _format_photon_feature(features[0])


def reverse_geocode(lat, lng):
    """Return { title, subtitle, label, lat, lng } for a latitude/longitude coordinate."""
    lat_val = float(lat)
    lng_val = float(lng)
    if lat_val < -90.0 or lat_val > 90.0 or lng_val < -180.0 or lng_val > 180.0:
        raise ValueError("Coordinates out of range.")

    lat_rounded = round(lat_val, 6)
    lng_rounded = round(lng_val, 6)
    provider = get_active_geo_provider()
    cache_key = f"{provider}:{round(lat_val, 4)}:{round(lng_val, 4)}"
    now_ts = time.time()

    cached_entry = _REVERSE_GEOCODE_CACHE.get(cache_key)
    if cached_entry and (now_ts - cached_entry["ts"]) < CACHE_TTL_SECONDS:
        return dict(cached_entry["result"])

    fallback = {
        "title": "Current Location",
        "subtitle": f"{lat_rounded:.4f}, {lng_rounded:.4f}",
        "label": f"Current Location ({lat_rounded:.4f}, {lng_rounded:.4f})",
        "lat": lat_rounded,
        "lng": lng_rounded,
    }

    try:
        result = (
            _reverse_geocode_aws(lat_rounded, lng_rounded)
            if provider == "aws"
            else _reverse_geocode_osm(lat_rounded, lng_rounded)
        )
        if result:
            result["lat"] = lat_rounded
            result["lng"] = lng_rounded
            _REVERSE_GEOCODE_CACHE[cache_key] = {"ts": now_ts, "result": dict(result)}
            return result
    except Exception as exc:
        logger.warning("Reverse geocode via %s failed (%s).", provider, str(exc))

    return fallback


def _is_valid_area_name(name, city_name=""):
    """Return True when name is a real local area/neighbourhood (not coords, POIs, or city totals)."""
    cleaned = str(name or "").strip()
    if not cleaned or _RAW_COORD_RE.match(cleaned):
        return False
    lowered = cleaned.lower()
    if lowered in _JUNK_EXACT_NAMES or lowered.startswith("near "):
        return False
    tokens = {tok.strip(".,:;!?()[]{}\"'/-") for tok in lowered.split()}
    if tokens & _JUNK_WORD_TOKENS or tokens & _ADMIN_JUNK_TOKENS:
        return False
    city_lower = str(city_name or "").strip().lower()
    if city_lower:
        if lowered == city_lower:
            return False
        if lowered.startswith(city_lower + " "):
            remainder = lowered[len(city_lower):].strip(" -–—,")
            if remainder in _CITY_QUALIFIER_SUFFIXES:
                return False
    return True


def _is_real_named_place(place_obj, city_name=""):
    """Return True when place_obj has a real area name (not empty, coords, or POI junk)."""
    if not isinstance(place_obj, dict):
        return False
    title = str(place_obj.get("title") or "").strip()
    label = str(place_obj.get("label") or "").strip()
    resolved_city = city_name or str(place_obj.get("subtitle") or "").strip()
    if not _is_valid_area_name(title, city_name=resolved_city):
        return False
    if label and _RAW_COORD_RE.match(label):
        return False
    return True


def _dedupe_named_places(candidates, max_items, city_name=""):
    """Deduplicate candidate areas by normalized short name and rounded coordinates."""
    deduped = []
    seen_coords = set()
    seen_titles = set()
    for item in candidates:
        if not _is_real_named_place(item, city_name=city_name):
            continue
        title_key = str(item["title"]).strip().lower()
        coord_key = (round(float(item["lat"]), 3), round(float(item["lng"]), 3))
        if title_key in seen_titles or coord_key in seen_coords:
            continue
        seen_titles.add(title_key)
        seen_coords.add(coord_key)
        deduped.append(item)
        if len(deduped) >= max_items:
            break
    return deduped


def _extract_aws_area_candidate(item, city_hint=""):
    """Return a normalized local neighbourhood dict from an AWS ResultItem, or None."""
    position = item.get("Position") or []
    if len(position) < 2:
        return None
    place_type = str(item.get("PlaceType") or "").strip()
    if place_type in _AWS_EXCLUDED_PLACE_TYPES:
        return None
    if place_type and place_type not in _AWS_AREA_PLACE_TYPES:
        return None

    title_text = str(item.get("Title") or "").strip()
    addr = item.get("Address") or {}
    subregion = addr.get("SubRegion")
    subregion_name = (
        subregion.get("Name") if isinstance(subregion, dict) else subregion
    )
    locality_name = str(addr.get("Locality") or "").strip()
    city_context = str(city_hint or locality_name or subregion_name or "").strip()

    sub_or_district = str(
        addr.get("SubDistrict") or addr.get("District") or addr.get("Block") or ""
    ).strip()

    if sub_or_district:
        area_name = sub_or_district
    elif place_type in _AWS_STRICT_AREA_PLACE_TYPES:
        area_name = title_text
    elif place_type == "Locality" or not place_type:
        # Only accept Locality when Title is a distinct local area, not the metro city itself
        if title_text and title_text.lower() not in {
            locality_name.lower(),
            city_hint.lower(),
            str(subregion_name or "").strip().lower(),
        }:
            area_name = title_text
        else:
            return None
    else:
        return None

    if title_text and not _is_valid_area_name(title_text, city_name=city_context):
        return None
    if not _is_valid_area_name(area_name, city_name=city_context):
        return None

    subtitle = (
        city_context
        if city_context and city_context.lower() != area_name.lower()
        else ""
    )
    return {
        "title": area_name,
        "subtitle": subtitle,
        "label": area_name,
        "lat": round(float(position[1]), 6),
        "lng": round(float(position[0]), 6),
    }


def _aws_search_text_areas(client, query_text, lat_val, lng_val, limit, city_hint=""):
    """Run AWS geo-places SearchText near centroid and keep only valid local areas."""
    kwargs = {
        "QueryText": query_text,
        "BiasPosition": [lng_val, lat_val],
        "Filter": {"Circle": {"Center": [lng_val, lat_val], "Radius": 12000}},
        "MaxResults": min(10, max(5, limit * 2)),
    }
    try:
        response = client.search_text(**kwargs)
    except Exception:
        kwargs.pop("Filter", None)
        response = client.search_text(**kwargs)

    areas = []
    for item in response.get("ResultItems") or []:
        cand = _extract_aws_area_candidate(item, city_hint=city_hint)
        if cand and haversine_distance_km(lat_val, lng_val, cand["lat"], cand["lng"]) <= 35.0:
            areas.append(cand)
    return areas


def _find_candidate_spots_aws(lat_val, lng_val, limit):
    """Discover real neighbourhoods/regions near (lat, lng) using AWS geo-places."""
    region_name = os.environ.get(
        "AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "ap-southeast-2")
    )
    client = boto3.client("geo-places", region_name=region_name)
    collected = []
    discovered_districts = []
    seen_districts = set()
    city_hint = ""

    for d_lat, d_lng in _GRID_OFFSETS_DEG:
        if len(_dedupe_named_places(collected, limit, city_name=city_hint)) >= limit:
            break
        try:
            response = client.reverse_geocode(
                QueryPosition=[lng_val + d_lng, lat_val + d_lat],
                MaxResults=limit,
            )
            for item in response.get("ResultItems") or []:
                place_type = str(item.get("PlaceType") or "").strip()
                addr = item.get("Address") or {}
                if not city_hint:
                    subregion = addr.get("SubRegion")
                    subregion_name = (
                        subregion.get("Name")
                        if isinstance(subregion, dict)
                        else subregion
                    )
                    city_hint = str(
                        addr.get("Locality") or subregion_name or ""
                    ).strip()
                candidate = _extract_aws_area_candidate(item, city_hint=city_hint)
                if candidate and haversine_distance_km(
                    lat_val, lng_val, candidate["lat"], candidate["lng"]
                ) <= 35.0:
                    collected.append(candidate)
                elif place_type != "PointOfInterest":
                    addr_dist = str(
                        addr.get("SubDistrict") or addr.get("District") or ""
                    ).strip()
                    if (
                        addr_dist
                        and addr_dist.lower() not in seen_districts
                        and _is_valid_area_name(addr_dist, city_name=city_hint)
                    ):
                        seen_districts.add(addr_dist.lower())
                        discovered_districts.append(addr_dist)
        except Exception:
            continue

    existing_titles = {
        c["title"].strip().lower()
        for c in _dedupe_named_places(collected, limit, city_name=city_hint)
    }
    for district_name in discovered_districts:
        if len(_dedupe_named_places(collected, limit, city_name=city_hint)) >= limit:
            break
        if district_name.lower() in existing_titles:
            continue
        try:
            q_text = f"{district_name}, {city_hint}" if city_hint else district_name
            collected.extend(
                _aws_search_text_areas(
                    client, q_text, lat_val, lng_val, limit, city_hint=city_hint
                )
            )
            existing_titles.add(district_name.lower())
        except Exception:
            continue

    if len(_dedupe_named_places(collected, limit, city_name=city_hint)) < limit:
        regional_queries = (
            [f"neighbourhood {city_hint}", f"layout block {city_hint}"]
            if city_hint
            else ["neighbourhood", "district locality"]
        )
        for q_text in regional_queries:
            if len(_dedupe_named_places(collected, limit, city_name=city_hint)) >= limit:
                break
            try:
                collected.extend(
                    _aws_search_text_areas(
                        client, q_text, lat_val, lng_val, limit, city_hint=city_hint
                    )
                )
            except Exception:
                continue

    return _dedupe_named_places(collected, limit, city_name=city_hint)


def _extract_photon_area_candidate(feature):
    """Return a clean area dict from a Photon feature when it is an area/neighbourhood."""
    if not isinstance(feature, dict):
        return None
    geometry = feature.get("geometry") or {}
    coords = geometry.get("coordinates") or []
    if len(coords) < 2:
        return None

    props = feature.get("properties") or {}
    osm_key = str(props.get("osm_key") or "").strip().lower()
    osm_value = str(props.get("osm_value") or "").strip().lower()
    if osm_key and osm_key != "place":
        return None
    if osm_value and osm_value not in _AREA_OSM_VALUES:
        return None

    area_name = str(
        props.get("name")
        or props.get("district")
        or props.get("locality")
        or props.get("suburb")
        or ""
    ).strip()
    city = str(
        props.get("city")
        or props.get("town")
        or props.get("village")
        or ""
    ).strip()
    if not _is_valid_area_name(area_name, city_name=city):
        return None
    subtitle = city if city and city.lower() != area_name.lower() else ""

    return {
        "title": area_name,
        "subtitle": subtitle,
        "label": area_name,
        "lat": round(float(coords[1]), 6),
        "lng": round(float(coords[0]), 6),
    }


def _query_photon_areas(url):
    """Fetch and filter Photon GeoJSON features into clean area candidates."""
    raw_payload = _http_get_json(url, headers={"User-Agent": OSM_USER_AGENT}, timeout=6)
    features = raw_payload.get("features") or [] if isinstance(raw_payload, dict) else []
    candidates = []
    city_hint = ""
    for feature in features:
        props = feature.get("properties") or {} if isinstance(feature, dict) else {}
        if not city_hint:
            city_hint = str(
                props.get("city") or props.get("town") or props.get("village") or ""
            ).strip()
        candidate = _extract_photon_area_candidate(feature)
        if candidate:
            candidates.append(candidate)
    return candidates, city_hint


def _find_candidate_spots_osm(lat_val, lng_val, limit):
    """Discover 4-6 distinct nearby neighbourhoods/areas via Photon place-tag queries."""
    collected = []
    had_success = False
    last_exc = None
    city_hint = ""
    tag_params = [("osm_tag", tag) for tag in _AREA_OSM_TAGS]

    # Sample a small grid of offsets around the centroid using Photon /api/ with strict place tags
    for d_lat, d_lng in _GRID_OFFSETS_DEG:
        if len(_dedupe_named_places(collected, limit)) >= limit:
            break
        sample_lat = lat_val + d_lat
        sample_lng = lng_val + d_lng
        try:
            rev_params = urllib.parse.urlencode(
                [("lat", f"{sample_lat:.6f}"), ("lon", f"{sample_lng:.6f}"), ("limit", str(limit))]
                + tag_params
            )
            rev_url = f"{PHOTON_REVERSE_URL}?{rev_params}"
            rev_candidates, found_city = _query_photon_areas(rev_url)
            had_success = True
            if found_city and not city_hint:
                city_hint = found_city
            for cand in rev_candidates:
                if haversine_distance_km(lat_val, lng_val, cand["lat"], cand["lng"]) <= 35.0:
                    collected.append(cand)
        except Exception as exc:
            last_exc = exc

        if d_lat == 0.0 and d_lng == 0.0 and city_hint and len(_dedupe_named_places(collected, limit)) < limit:
            try:
                api_params = urllib.parse.urlencode(
                    [
                        ("q", city_hint),
                        ("lat", f"{lat_val:.6f}"),
                        ("lon", f"{lng_val:.6f}"),
                        ("limit", str(min(10, limit * 2))),
                    ]
                    + tag_params
                )
                api_url = f"{PHOTON_SEARCH_URL}?{api_params}"
                api_candidates, _ = _query_photon_areas(api_url)
                had_success = True
                for cand in api_candidates:
                    if haversine_distance_km(lat_val, lng_val, cand["lat"], cand["lng"]) <= 35.0:
                        collected.append(cand)
            except Exception as exc:
                last_exc = exc

    deduped = _dedupe_named_places(collected, limit)
    if deduped:
        return deduped, had_success

    if not had_success and last_exc is not None:
        raise last_exc
    return [], had_success


def find_candidate_spots(lat: float, lng: float, limit: int = 5):
    """Return up to `limit` real, named, nearby neighbourhoods/areas around (lat, lng)."""
    lat_val = float(lat)
    lng_val = float(lng)
    if lat_val < -90.0 or lat_val > 90.0 or lng_val < -180.0 or lng_val > 180.0:
        raise ValueError("Coordinates out of range.")

    safe_limit = max(1, min(10, int(limit)))
    provider = get_active_geo_provider()
    cache_key = f"{provider}:{safe_limit}:{round(lat_val, 3)}:{round(lng_val, 3)}"
    now_ts = time.time()

    cached_entry = _CANDIDATE_SPOTS_CACHE.get(cache_key)
    if cached_entry:
        ttl_limit = (
            CACHE_TTL_SECONDS
            if len(cached_entry["results"]) > 0
            else EMPTY_CACHE_TTL_SECONDS
        )
        if (now_ts - cached_entry["ts"]) < ttl_limit:
            return list(cached_entry["results"])

    results = []
    try:
        if provider == "aws":
            results = _find_candidate_spots_aws(lat_val, lng_val, safe_limit)
            should_cache = True
        else:
            results, should_cache = _find_candidate_spots_osm(lat_val, lng_val, safe_limit)
        if should_cache:
            _CANDIDATE_SPOTS_CACHE[cache_key] = {
                "ts": now_ts,
                "results": list(results),
            }
    except Exception as exc:
        logger.warning("Candidate spot discovery via %s failed (%s).", provider, str(exc))
        results = []

    return results


def _calculate_matrix_aws_detailed(origins, destinations, mode_name):
    """Compute travel matrix via AWS geo-routes and report per-cell fallback counts."""
    region_name = os.environ.get(
        "AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "ap-southeast-2")
    )
    travel_mode = "Car"
    origin_items = []
    dest_items = []
    rows = []
    cell_error_count = 0

    if mode_name == "bike":
        travel_mode = "Scooter"
    elif mode_name == "metro":
        travel_mode = "Pedestrian"
    else:
        travel_mode = "Car"

    for i in range(len(origins)):
        origin_items.append({"Position": [origins[i]["lng"], origins[i]["lat"]]})
    for i in range(len(destinations)):
        dest_items.append(
            {"Position": [destinations[i]["lng"], destinations[i]["lat"]]}
        )

    client = boto3.client("geo-routes", region_name=region_name)
    request_kwargs = {
        "Origins": origin_items,
        "Destinations": dest_items,
        "TravelMode": travel_mode,
    }
    if travel_mode in ("Car", "Scooter"):
        request_kwargs["DepartureTime"] = "Now"
        request_kwargs["Traffic"] = {"Usage": "UseTrafficData"}
    response = client.calculate_route_matrix(**request_kwargs)
    raw_matrix = response.get("RouteMatrix") or []
    if not raw_matrix:
        raise ValueError("Empty RouteMatrix returned from geo-routes.")

    for i in range(len(origins)):
        row_cells = []
        for j in range(len(destinations)):
            raw_cell = (
                raw_matrix[i][j]
                if i < len(raw_matrix) and j < len(raw_matrix[i])
                else {"Error": "MissingMatrixCell"}
            )
            if raw_cell.get("Error"):
                cell_error_count += 1
                row_cells.append(
                    _estimate_pair_haversine(origins[i], destinations[j], mode_name)
                )
            else:
                duration_secs = float(raw_cell.get("Duration", 0))
                distance_meters = float(raw_cell.get("Distance", 0))
                if mode_name == "metro":
                    distance_km = round(max(0.2, distance_meters / 1000.0), 2)
                    duration_mins = max(4, round((distance_km / 34.0) * 60.0) + 3)
                else:
                    distance_km = round(max(0.2, distance_meters / 1000.0), 2)
                    duration_mins = max(4, round(duration_secs / 60.0))
                row_cells.append(
                    {
                        "duration_mins": int(duration_mins),
                        "distance_km": distance_km,
                    }
                )
        rows.append(row_cells)

    return rows, cell_error_count


def _calculate_matrix_aws(origins, destinations, mode_name):
    """Compute travel matrix via Amazon Location Service geo-routes."""
    rows, _ = _calculate_matrix_aws_detailed(origins, destinations, mode_name)
    return rows


def _calculate_matrix_osrm(origins, destinations, mode_name):
    """Compute travel matrix via OSRM public table API with Haversine fallback."""
    coords = []
    origin_indices = []
    dest_indices = []
    coord_str = ""
    src_param = ""
    dst_param = ""
    url = ""
    response = {}
    durations = []
    distances = []
    rows = []
    row_cells = []
    raw_dur = None
    raw_dist = None
    dur_mins = 0
    dist_km = 0.0

    if mode_name == "metro":
        for i in range(len(origins)):
            row_cells = []
            for j in range(len(destinations)):
                row_cells.append(
                    _estimate_pair_haversine(origins[i], destinations[j], "metro")
                )
            rows.append(row_cells)
        return rows

    for i in range(len(origins)):
        coords.append(f"{origins[i]['lng']},{origins[i]['lat']}")
        origin_indices.append(str(i))

    for j in range(len(destinations)):
        coords.append(f"{destinations[j]['lng']},{destinations[j]['lat']}")
        dest_indices.append(str(len(origins) + j))

    coord_str = ";".join(coords)
    src_param = ";".join(origin_indices)
    dst_param = ";".join(dest_indices)
    url = (
        f"{OSRM_TABLE_URL}/{coord_str}"
        f"?sources={src_param}&destinations={dst_param}&annotations=duration,distance"
    )

    response = _http_get_json(url, headers={"User-Agent": OSM_USER_AGENT}, timeout=6)
    durations = response.get("durations") or []
    distances = response.get("distances") or []

    for i in range(len(origins)):
        row_cells = []
        for j in range(len(destinations)):
            raw_dur = (
                durations[i][j]
                if i < len(durations) and j < len(durations[i])
                else None
            )
            raw_dist = (
                distances[i][j]
                if i < len(distances) and j < len(distances[i])
                else None
            )
            if raw_dur is None or raw_dist is None:
                row_cells.append(
                    _estimate_pair_haversine(origins[i], destinations[j], mode_name)
                )
            else:
                dist_km = round(max(0.2, float(raw_dist) / 1000.0), 2)
                dur_mins = max(4, round(float(raw_dur) / 60.0))
                if mode_name == "bike":
                    dur_mins = max(4, round(dur_mins * 0.8))
                row_cells.append(
                    {
                        "duration_mins": int(dur_mins),
                        "distance_km": dist_km,
                    }
                )
        rows.append(row_cells)

    return rows


def calculate_travel_matrix(origins, destinations, mode="car"):
    """Return travel durations (mins) and distances (km) for origin-destination pairs."""
    normalized_origins = []
    normalized_destinations = []
    mode_name = "car"
    provider = "osm"
    cache_key = ""
    now_ts = 0.0
    cached_entry = None
    rows = []
    row_cells = []
    matrix_result = {}

    if not origins or not destinations:
        return {
            "rows": [],
            "provider": get_active_geo_provider(),
            "provider_label": get_geo_provider_label(),
            "traffic_source": get_traffic_source_tag(),
            "mode": str(mode or "car").lower(),
            "is_fallback": False,
            "fallback_reason": "",
        }

    for i in range(len(origins)):
        normalized_origins.append(normalize_location(origins[i]))
    for i in range(len(destinations)):
        normalized_destinations.append(normalize_location(destinations[i]))

    mode_name = str(mode or "car").strip().lower()
    if mode_name not in ("car", "bike", "metro"):
        raise ValueError(f"Unsupported transport mode: {mode}")

    provider = get_active_geo_provider()
    cache_key = json.dumps(
        {
            "provider": provider,
            "mode": mode_name,
            "origins": normalized_origins,
            "destinations": normalized_destinations,
        },
        sort_keys=True,
    )
    now_ts = time.time()
    cached_entry = _MATRIX_CACHE.get(cache_key)
    if cached_entry and (now_ts - cached_entry["ts"]) < CACHE_TTL_SECONDS:
        return cached_entry["result"]

    traffic_source = "estimated_osm"
    is_fallback = False
    fallback_reason = ""
    total_cells = len(normalized_origins) * len(normalized_destinations)
    try:
        if provider == "aws":
            rows, cell_errors = _calculate_matrix_aws_detailed(
                normalized_origins, normalized_destinations, mode_name
            )
            if cell_errors >= total_cells:
                traffic_source = "fallback_estimate"
                is_fallback = True
                fallback_reason = (
                    "Traffic routing unavailable for requested pairs; using distance-based travel estimates."
                )
            elif cell_errors > 0:
                traffic_source = "live_aws"
                is_fallback = True
                fallback_reason = (
                    "Partial traffic routing errors returned by geo-routes; affected routes use distance estimates."
                )
            else:
                traffic_source = "live_aws"
        else:
            rows = _calculate_matrix_osrm(
                normalized_origins, normalized_destinations, mode_name
            )
            traffic_source = "estimated_osm"
    except Exception as exc:
        logger.warning(
            "Routing matrix via %s failed (%s); falling back to Haversine road-factor.",
            provider,
            str(exc),
        )
        traffic_source = "fallback_estimate" if provider == "aws" else "estimated_osm"
        is_fallback = True
        fallback_reason = (
            f"Traffic routing unavailable ({str(exc)[:100]}); using distance-based travel estimates."
        )
        rows = []
        for i in range(len(normalized_origins)):
            row_cells = []
            for j in range(len(normalized_destinations)):
                row_cells.append(
                    _estimate_pair_haversine(
                        normalized_origins[i], normalized_destinations[j], mode_name
                    )
                )
            rows.append(row_cells)

    matrix_result = {
        "rows": rows,
        "provider": provider,
        "provider_label": get_geo_provider_label(),
        "traffic_source": traffic_source,
        "mode": mode_name,
        "is_fallback": is_fallback,
        "fallback_reason": fallback_reason,
    }
    _MATRIX_CACHE[cache_key] = {
        "ts": now_ts,
        "result": matrix_result,
    }

    return matrix_result


def reset_geo_caches():
    """Clear in-memory geocoding and routing caches (used by tests)."""
    cleared = (
        len(_PLACE_SEARCH_CACHE)
        + len(_REVERSE_GEOCODE_CACHE)
        + len(_CANDIDATE_SPOTS_CACHE)
        + len(_MATRIX_CACHE)
    )
    _PLACE_SEARCH_CACHE.clear()
    _REVERSE_GEOCODE_CACHE.clear()
    _CANDIDATE_SPOTS_CACHE.clear()
    _MATRIX_CACHE.clear()
    return cleared
