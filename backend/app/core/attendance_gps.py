"""Shared attendance GPS normalization, server-side geofence enforcement, and persistence helpers."""

from __future__ import annotations

import json
import math
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import AppError

_EARTH_RADIUS_METERS = 6_371_000.0
_OFFICE_WORK_MODES = {
    "",
    "office",
    "wfo",
    "in-office",
    "in office",
    "on-site",
    "onsite",
}
_WFH_WORK_MODES = {
    "wfh",
    "work from home",
    "work-from-home",
    "work_from_home",
    "home",
}
_REMOTE_WORK_MODES = {
    "remote",
    "remote work",
    "remote-work",
    "remote_work",
    "field",
    "travel",
}
_UNTRUSTED_CLIENT_GEOFENCE_KEYS = (
    "inGeofence",
    "isInside",
    "isInsideOffice",
    "distanceMeters",
    "geofence",
)


def _safe_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except Exception:
        return None


def _safe_int(val: Any) -> int | None:
    num = _safe_float(val)
    if num is None:
        return None
    return int(round(num))


def is_valid_lat_lng(lat: float | None, lng: float | None) -> bool:
    return (
        lat is not None
        and lng is not None
        and -90.0 <= lat <= 90.0
        and -180.0 <= lng <= 180.0
    )


def haversine_distance_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in meters between two WGS84 coordinates."""
    r_lat1 = math.radians(lat1)
    r_lat2 = math.radians(lat2)
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2.0) ** 2
        + math.cos(r_lat1) * math.cos(r_lat2) * math.sin(d_lon / 2.0) ** 2
    )
    a = min(1.0, max(0.0, a))
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return _EARTH_RADIUS_METERS * c


def normalize_work_mode(work_mode: str | None) -> str:
    """Validate and normalize attendance workMode into canonical value: office | wfh | remote.

    Empty/None defaults to 'office' (never 'remote'). Unknown values fail closed with HTTP 400.
    """
    raw = str(work_mode if work_mode is not None else "office").strip().lower()
    if raw in _OFFICE_WORK_MODES:
        return "office"
    if raw in _WFH_WORK_MODES:
        return "wfh"
    if raw in _REMOTE_WORK_MODES:
        return "remote"
    raise AppError(
        status.HTTP_400_BAD_REQUEST,
        f"Invalid workMode '{work_mode}'. Allowed values: office, wfh, remote.",
        code="INVALID_WORK_MODE",
    )


def is_office_work_mode(work_mode: str | None) -> bool:
    return normalize_work_mode(work_mode) == "office"


def parse_json_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if not raw or not isinstance(raw, str):
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _extract_coords_from_dict(raw: dict[str, Any]) -> tuple[float | None, float | None]:
    lat_raw = raw.get("latitude") if raw.get("latitude") is not None else raw.get("lat")
    lng_raw = (
        raw.get("longitude")
        if raw.get("longitude") is not None
        else (raw.get("lng") if raw.get("lng") is not None else raw.get("lon"))
    )
    return _safe_float(lat_raw), _safe_float(lng_raw)


def _normalize_office_entry(entry: Any, fallback_name: str = "Office") -> dict[str, Any] | None:
    if not isinstance(entry, dict):
        return None
    lat, lng = _extract_coords_from_dict(entry)
    radius_raw = (
        entry.get("geofenceRadiusMeters")
        if entry.get("geofenceRadiusMeters") is not None
        else (
            entry.get("radiusMeters")
            if entry.get("radiusMeters") is not None
            else entry.get("radius")
        )
    )
    radius = _safe_float(radius_raw)
    if not is_valid_lat_lng(lat, lng) or radius is None or radius <= 0:
        return None
    name = str(entry.get("name") or entry.get("campusName") or fallback_name).strip() or fallback_name
    return {
        "name": name,
        "latitude": lat,
        "longitude": lng,
        "radiusMeters": radius,
    }


def load_tenant_office_geofences(db: Session, tenant_id: str | None) -> list[dict[str, Any]]:
    """Load strictly tenant-scoped office geofence configs from DashboardState.

    Never falls back to hardcoded coordinates or another tenant's settings.
    """
    if not tenant_id:
        return []
    from app.models.core import DashboardState

    store_key = f"{tenant_id}::hrms_work_mode_settings_v1"
    row = db.scalars(
        select(DashboardState).where(DashboardState.store_key == store_key)
    ).first()
    if not row or not row.value_text:
        return []

    cfg = parse_json_dict(row.value_text)
    if not cfg:
        return []

    offices: list[dict[str, Any]] = []
    primary = _normalize_office_entry(cfg.get("primaryOffice"), fallback_name="Primary Office")
    if primary:
        offices.append(primary)

    for idx, sec in enumerate(cfg.get("secondaryOffices") or []):
        parsed = _normalize_office_entry(sec, fallback_name=f"Office {idx + 2}")
        if parsed:
            offices.append(parsed)

    for idx, loc in enumerate(cfg.get("locations") or []):
        parsed = _normalize_office_entry(loc, fallback_name=f"Location {idx + 1}")
        if parsed:
            offices.append(parsed)

    return offices


def _select_check_in_candidate(
    incoming_loc: Any = None,
    explicit_check_in: Any = None,
) -> dict[str, Any] | None:
    if isinstance(explicit_check_in, dict) and explicit_check_in:
        return explicit_check_in
    if isinstance(incoming_loc, dict) and incoming_loc:
        nested = incoming_loc.get("checkInLocation") or incoming_loc.get("punchInGps")
        if isinstance(nested, dict) and nested:
            return nested
        return incoming_loc
    return None


def enforce_office_geofence(
    db: Session,
    tenant_id: str | None,
    work_mode: str | None,
    incoming_loc: Any = None,
    *,
    explicit_check_in: Any = None,
) -> dict[str, Any] | None:
    """Enforce server-side office geofence validation for Office check-ins.

    Returns a server-authoritative geofence result dict for Office punches,
    or None for non-Office (WFH/Remote) modes so existing flows remain intact.
    Never trusts client-provided inGeofence / isInsideOffice / distanceMeters flags.
    """
    if not is_office_work_mode(work_mode):
        return None

    candidate = _select_check_in_candidate(incoming_loc, explicit_check_in)
    if not candidate:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "GPS location coordinates are required for Office check-in.",
            code="GEOFENCE_COORDS_REQUIRED",
        )

    is_simulated = bool(candidate.get("isSimulated", False)) or str(
        candidate.get("source") or ""
    ).strip().lower() == "simulated_gps"
    if is_simulated:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "Simulated GPS locations are not permitted for Office check-in. Enable live device location and try again.",
            code="GEOFENCE_SIMULATED_GPS",
        )

    lat_raw = candidate.get("latitude") if candidate.get("latitude") is not None else candidate.get("lat")
    lng_raw = (
        candidate.get("longitude")
        if candidate.get("longitude") is not None
        else (candidate.get("lng") if candidate.get("lng") is not None else candidate.get("lon"))
    )
    if lat_raw is None or lng_raw is None or lat_raw == "" or lng_raw == "":
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "GPS location coordinates are required for Office check-in.",
            code="GEOFENCE_COORDS_REQUIRED",
        )

    lat, lng = _safe_float(lat_raw), _safe_float(lng_raw)
    if not is_valid_lat_lng(lat, lng):
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "Invalid GPS coordinates. Latitude must be between -90 and 90, and longitude between -180 and 180.",
            code="GEOFENCE_INVALID_COORDS",
        )

    offices = load_tenant_office_geofences(db, tenant_id)
    if not offices:
        raise AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Office geofence configuration is missing or invalid for this organization. Please contact HR or Admin.",
            code="GEOFENCE_NOT_CONFIGURED",
        )

    nearest: dict[str, Any] | None = None
    nearest_distance = float("inf")
    inside_office: dict[str, Any] | None = None
    inside_distance = float("inf")

    for office in offices:
        dist = haversine_distance_meters(lat, lng, office["latitude"], office["longitude"])
        if dist < nearest_distance:
            nearest_distance = dist
            nearest = office
        # Inclusive boundary: coordinates exactly on the radius are allowed.
        if dist <= office["radiusMeters"] and dist < inside_distance:
            inside_distance = dist
            inside_office = office

    if inside_office is not None:
        return {
            "inGeofence": True,
            "isInside": True,
            "distanceMeters": int(round(inside_distance)),
            "radiusMeters": int(round(inside_office["radiusMeters"])),
            "campusName": inside_office["name"],
            "status": "inside",
            "verifiedBy": "server",
        }

    assert nearest is not None
    raise AppError(
        status.HTTP_403_FORBIDDEN,
        (
            f"Office check-in rejected: you are {int(round(nearest_distance))}m from "
            f"{nearest['name']} (allowed radius: {int(round(nearest['radiusMeters']))}m)."
        ),
        code="OUTSIDE_OFFICE_GEOFENCE",
        extra={
            "distanceMeters": int(round(nearest_distance)),
            "radiusMeters": int(round(nearest["radiusMeters"])),
            "campusName": nearest["name"],
        },
    )


def normalize_gps_payload(
    raw: Any,
    *,
    server_geofence: dict[str, Any] | None = None,
    strip_untrusted_geofence: bool = True,
) -> dict[str, Any]:
    """Normalize incoming GPS payload from any dashboard into one canonical structure.

    When strip_untrusted_geofence=True (default for all incoming client payloads),
    client-provided geofence flags are discarded unless overwritten by server_geofence.
    """
    if not isinstance(raw, dict) or not raw:
        return {}

    lat, lng = _extract_coords_from_dict(raw)

    label = raw.get("label") or raw.get("address") or raw.get("areaCity") or ""
    address = raw.get("address") or raw.get("label") or raw.get("areaCity") or ""
    if lat is not None and lng is not None and not label:
        label = f"{lat:.4f}, {lng:.4f}"
        address = address or label

    if lat is None and lng is None and not label and not address:
        return {}

    result: dict[str, Any] = dict(raw)
    for container_key in ("checkInLocation", "checkOutLocation", "punchInGps", "punchOutGps"):
        result.pop(container_key, None)

    if strip_untrusted_geofence:
        for key in _UNTRUSTED_CLIENT_GEOFENCE_KEYS:
            result.pop(key, None)

    if lat is not None and lng is not None:
        result["latitude"] = lat
        result["longitude"] = lng
        result["lat"] = lat
        result["lng"] = lng
        result["lon"] = lng

    if raw.get("accuracy") is not None:
        acc = _safe_int(raw.get("accuracy"))
        if acc is not None:
            result["accuracy"] = acc

    if label:
        result["label"] = str(label)
    if address:
        result["address"] = str(address)
    if raw.get("areaCity"):
        result["areaCity"] = str(raw["areaCity"])

    if server_geofence is not None:
        result["inGeofence"] = bool(server_geofence.get("isInside", False))
        if server_geofence.get("distanceMeters") is not None:
            result["distanceMeters"] = int(server_geofence["distanceMeters"])
        result["geofence"] = dict(server_geofence)

    if raw.get("capturedAt") or raw.get("timestamp"):
        ts = str(raw.get("capturedAt") or raw.get("timestamp"))
        result["capturedAt"] = ts
        result["timestamp"] = ts

    result["shared"] = bool(raw.get("shared", lat is not None and lng is not None))
    result["isSimulated"] = bool(raw.get("isSimulated", False))
    result["source"] = str(
        raw.get("source") or ("simulated_gps" if result["isSimulated"] else "device_gps")
    )
    return result


def resolve_record_locations(record: Any) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Extract normalized (check_in_loc, check_out_loc, unified_location) from an AttendanceRecord."""
    legacy_loc = parse_json_dict(getattr(record, "location_json", "{}"))
    stored_in = parse_json_dict(getattr(record, "check_in_location_json", "{}"))
    stored_out = parse_json_dict(getattr(record, "check_out_location_json", "{}"))

    # Preserve already-persisted server geofence values when reading from DB.
    check_in_loc = normalize_gps_payload(
        stored_in or legacy_loc.get("checkInLocation") or legacy_loc.get("punchInGps") or legacy_loc,
        strip_untrusted_geofence=False,
    )
    check_out_loc = normalize_gps_payload(
        stored_out or legacy_loc.get("checkOutLocation") or legacy_loc.get("punchOutGps"),
        strip_untrusted_geofence=False,
    )

    unified: dict[str, Any] = {}
    primary = check_in_loc or check_out_loc
    if primary:
        unified.update(primary)
    if check_in_loc:
        unified["checkInLocation"] = check_in_loc
    if check_out_loc:
        unified["checkOutLocation"] = check_out_loc
    return check_in_loc, check_out_loc, unified


def apply_punch_locations(
    record: Any,
    incoming_loc: Any = None,
    *,
    explicit_check_in: Any = None,
    explicit_check_out: Any = None,
    is_check_in: bool = False,
    is_check_out: bool = False,
    server_geofence: dict[str, Any] | None = None,
) -> None:
    """Persist Check-In GPS and Check-Out GPS into dedicated columns while keeping location_json synced."""
    cur_in, cur_out, _ = resolve_record_locations(record)

    loc_dict = incoming_loc if isinstance(incoming_loc, dict) else {}
    nested_in = normalize_gps_payload(
        explicit_check_in or loc_dict.get("checkInLocation") or loc_dict.get("punchInGps"),
        server_geofence=server_geofence if is_check_in else None,
        strip_untrusted_geofence=True,
    )
    nested_out = normalize_gps_payload(
        explicit_check_out or loc_dict.get("checkOutLocation") or loc_dict.get("punchOutGps"),
        strip_untrusted_geofence=True,
    )
    flat_loc = normalize_gps_payload(
        loc_dict,
        server_geofence=server_geofence if is_check_in else None,
        strip_untrusted_geofence=True,
    )

    if nested_in:
        cur_in = nested_in
    elif flat_loc and (is_check_in or (not is_check_out and not cur_in)):
        cur_in = flat_loc

    if nested_out:
        cur_out = nested_out
    elif flat_loc and is_check_out:
        cur_out = flat_loc

    record.check_in_location_json = json.dumps(cur_in) if cur_in else "{}"
    record.check_out_location_json = json.dumps(cur_out) if cur_out else "{}"

    unified: dict[str, Any] = {}
    primary = cur_in or cur_out
    if primary:
        unified.update(primary)
    if cur_in:
        unified["checkInLocation"] = cur_in
    if cur_out:
        unified["checkOutLocation"] = cur_out
    record.location_json = json.dumps(unified)
