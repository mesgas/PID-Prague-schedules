from __future__ import annotations

from attrs import asdict, converters, define, field, fields
from datetime import datetime
from functools import reduce
import re
from typing import Any
import unicodedata

from .const import RouteType


def fold(text: str) -> str:
    """Lowercase and strip accents, so "praha" matches "Praha" and "klanovice" "Klánovice"."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def parse_terms(value: str | None) -> list[str]:
    """Split a comma/semicolon separated option into folded, non-empty search terms."""
    if not value:
        return []
    return [term for term in (fold(part.strip()) for part in re.split(r"[,;]", value)) if term]


def filter_departures(
    departures: list[dict[str, Any]],
    include: list[str],
    exclude: list[str],
    line_include: list[str] | None = None,
    line_exclude: list[str] | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Keep the raw API departures that match the destination and line filters.

    Destination (trip.headsign): `include`, if non-empty, must have at least one of its
    terms contained in the headsign, `exclude` none of them. Terms are already folded
    (see parse_terms), so "praha" covers "Praha hl.n." and "Praha Masarykovo nádraží".

    Line (route.short_name): same idea but the whole line name has to be equal, not just
    contained, otherwise "S1" would also let "S10" through.
    """
    line_include = line_include or []
    line_exclude = line_exclude or []
    kept: list[dict[str, Any]] = []
    for departure in departures:
        headsign = fold(str((departure.get("trip") or {}).get("headsign") or ""))
        line = fold(str((departure.get("route") or {}).get("short_name") or ""))
        if include and not any(term in headsign for term in include):
            continue
        if exclude and any(term in headsign for term in exclude):
            continue
        if line_include and line not in line_include:
            continue
        if line_exclude and line in line_exclude:
            continue
        kept.append(departure)
        if limit is not None and len(kept) >= limit:
            break
    return kept


# Based on PID Departure Board schema in https://api.golemio.cz/pid/docs/openapi/.
ROUTE_TYPES_NUM = {
    0: RouteType.TRAM,
    1: RouteType.METRO,
    2: RouteType.TRAIN,
    3: RouteType.BUS,
    4: RouteType.FERRY,
    7: RouteType.FUNICULAR,
    11: RouteType.TROLLEYBUS
}

def parse_route_type(num: int | None) -> RouteType:
    if num is None:
        return RouteType.UNKNOWN
    return ROUTE_TYPES_NUM.get(num) or RouteType.UNKNOWN

parse_datetime = converters.optional(datetime.fromisoformat)


# Based on PID Departure Board schema in https://api.golemio.cz/pid/docs/openapi/.
@define(kw_only=True)
class DepartureData:
    arrival_time_est: datetime | None = field(metadata={"src": "arrival_timestamp.predicted"}, converter=parse_datetime)
    arrival_time_sched: datetime | None = field(metadata={"src": "arrival_timestamp.scheduled"}, converter=parse_datetime)
    departure_time_est: datetime | None = field(metadata={"src": "departure_timestamp.predicted"}, converter=parse_datetime)
    departure_time_sched: datetime | None = field(metadata={"src": "departure_timestamp.scheduled"}, converter=parse_datetime)
    departure_in_min: str | None = field(metadata={"src": "departure_timestamp.minutes"})
    is_delay_avail: bool = field(metadata={"src": "delay.is_available"})
    delay_min: int | None = field(metadata={"src": "delay.minutes"})
    delay_sec: int | None = field(metadata={"src": "delay.seconds"})
    route_name: str | None = field(metadata={"src": "route.short_name"})
    route_type: RouteType = field(metadata={"src": "route.type"}, converter=parse_route_type)
    train_number: str | None = field(metadata={"src": "trip.short_name"})
    trip_id: str = field(metadata={"src": "trip.id"})
    trip_direction: str | None = field(metadata={"src": "trip.direction"})
    trip_headsign: str = field(metadata={"src": "trip.headsign"})
    is_air_conditioned: bool = field(metadata={"src": "trip.is_air_conditioned"})
    is_at_stop: bool = field(metadata={"src": "trip.is_at_stop"})
    is_canceled: bool = field(metadata={"src": "trip.is_canceled"})
    is_night: bool = field(metadata={"src": "route.is_night"})
    is_regional: bool = field(metadata={"src": "route.is_regional"})
    is_substitute: bool = field(metadata={"src": "route.is_substitute_transport"})
    is_wheelchair_accessible: bool = field(metadata={"src": "trip.is_wheelchair_accessible"})
    last_stop_id: str | None = field(metadata={"src": "last_stop.id"})
    last_stop_name: str | None = field(metadata={"src": "last_stop.name"})
    stop_id: str = field(metadata={"src": "stop.id"})
    stop_platform: str | None = field(metadata={"src": "stop.platform_code"})

    @staticmethod
    def from_api(data: dict[str, Any]) -> DepartureData:
        """Create a DepartureData from the PID Departure Board API response."""
        attrs: dict[str, Any] = {}
        for f in fields(DepartureData):  # type: ignore[Any]
            keypath: str = f.metadata["src"]  # type: ignore[Any]
            attrs[f.name] = dig(data, keypath.split("."))  # type: ignore[Any]
        return DepartureData(**attrs)  # type: ignore[Any]

    def as_dict(self) -> dict[str, Any]:
        """Return data as a dict."""
        return asdict(self)


def dig(d: dict[str, Any], keypath: list[str]) -> Any:  # type: ignore[Any]
    return reduce(dict.__getitem__, keypath, d)  # type: ignore[reportUnknownArgumentType]


def dig_safe(d: dict[str, Any] | None, keypath: list[str]) -> Any:
    """Like dig(), but returns None instead of raising if any step is missing or None."""
    current: Any = d
    for key in keypath:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


# Based on the VehiclepositionCompound schema in https://api.golemio.cz/pid/docs/openapi/.
@define(kw_only=True)
class VehiclePosition:
    """Live GPS position of a single tracked trip."""

    latitude: float | None
    longitude: float | None
    bearing: float | None
    speed: float | None
    delay_sec: int | None
    is_tracking: bool | None
    is_canceled: bool | None

    @staticmethod
    def from_api(data: dict[str, Any]) -> VehiclePosition | None:
        """Create a VehiclePosition from the /v2/vehiclepositions/{id} API response.

        Returns None if the trip has no last known position yet (e.g. it hasn't started).
        """
        last_position = dig_safe(data, ["properties", "last_position"])
        if not last_position:
            return None
        coordinates = dig_safe(last_position, ["geometry", "coordinates"]) or [None, None]
        return VehiclePosition(
            longitude=coordinates[0],
            latitude=coordinates[1],
            bearing=dig_safe(last_position, ["properties", "bearing"]),
            speed=dig_safe(last_position, ["properties", "speed"]),
            delay_sec=dig_safe(last_position, ["properties", "delay", "actual"]),
            is_tracking=dig_safe(last_position, ["properties", "tracking"]),
            is_canceled=dig_safe(last_position, ["properties", "is_canceled"]),
        )
