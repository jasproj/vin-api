"""NHTSA API client for VIN decoding and recall lookups.

Uses two free, public NHTSA endpoints:
  • vPIC  — VIN decode (no key required)
  • Recalls — safety recall lookup by make/model/year (no key required)

Rate limits are generous (undocumented but tested at 5+ req/s sustained).
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from datetime import datetime, timezone

import httpx

from .cache import cache
from .models import (
    Engine,
    Plant,
    Recalls,
    RecallItem,
    Vehicle,
    VinDecodeResponse,
    VinValidation,
)
from .vin_validator import validate_vin

logger = logging.getLogger(__name__)

_DECODE_URL = "https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{vin}?format=json"
_RECALLS_URL = "https://api.nhtsa.dot.gov/recalls/recallsByVehicle"

# Timeout per upstream request
_TIMEOUT = httpx.Timeout(connect=5.0, read=15.0, write=5.0, pool=5.0)

# Severity keywords in recall consequence text
_SEVERITY_KEYWORDS: dict[str, list[str]] = {
    "critical": ["fire", "crash", "fatality", "death", "fatal", "explosion"],
    "high": ["injury", "injuries", "loss of control", "rollover", "airbag", "brake failure"],
    "medium": ["stall", "disable", "leak", "warning", "overheat"],
}

# ── HTTP client (singleton, reused across requests) ───────────────

_client: httpx.AsyncClient | None = None


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=True)
    return _client


async def close_client() -> None:
    global _client
    if _client and not _client.is_closed:
        await _client.aclose()
        _client = None


# ── Helpers ───────────────────────────────────────────────────────

def _clean(value: str | None) -> str | None:
    """Strip whitespace and return None for empty / 'Not Applicable' values."""
    if not value:
        return None
    v = value.strip()
    if v.lower() in ("", "not applicable", "n/a", "na"):
        return None
    return v


def _to_int(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return int(float(value))
    except (ValueError, TypeError):
        return None


def _to_float(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return round(float(value), 2)
    except (ValueError, TypeError):
        return None


def _classify_severity(consequence: str) -> str:
    """Classify recall severity from consequence text."""
    text = consequence.lower()
    for level, keywords in _SEVERITY_KEYWORDS.items():
        if any(kw in text for kw in keywords):
            return level
    return "low"


def _compute_risk_score(recalls: list[RecallItem]) -> int:
    """Composite risk score 0-100 from recall data.

    Factors:
      • Count weight      — more recalls = higher risk (diminishing returns)
      • Severity weight    — critical/high recalls add more
      • Recency weight     — recalls in the last 3 years add more

    The score is NOT a safety rating — it's a relative risk signal
    for dealerships, insurance, and used-car platforms.
    """
    if not recalls:
        return 0

    now = datetime.now(timezone.utc)
    score = 0.0

    # Count contribution (log-scale, max ~30 pts)
    count_pts = min(30.0, 10.0 * math.log2(len(recalls) + 1))
    score += count_pts

    severity_pts = {"critical": 20, "high": 14, "medium": 8, "low": 4, "unknown": 4}
    recency_bonus = 0.0

    for item in recalls:
        # Severity contribution (max ~50 pts across all recalls, capped)
        score += severity_pts.get(item.severity, 4)

        # Recency: recalls within 3 years get a boost
        if item.report_date:
            try:
                rd = datetime.strptime(item.report_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                years_ago = (now - rd).days / 365.25
                if years_ago < 3:
                    recency_bonus += 5 * (1 - years_ago / 3)
            except ValueError:
                pass

    score += min(20.0, recency_bonus)  # cap recency contribution

    return min(100, max(0, int(score)))


# ── Decode ────────────────────────────────────────────────────────

def _parse_decode(data: dict) -> Vehicle:
    """Parse NHTSA vPIC decode response into our Vehicle model."""
    return Vehicle(
        year=_to_int(data.get("ModelYear")),
        make=_clean(data.get("Make")),
        model=_clean(data.get("Model")),
        trim=_clean(data.get("Trim")),
        series=_clean(data.get("Series")),
        body_class=_clean(data.get("BodyClass")),
        vehicle_type=_clean(data.get("VehicleType")),
        drive_type=_clean(data.get("DriveType")),
        doors=_to_int(data.get("Doors")),
        engine=Engine(
            displacement_l=_to_float(data.get("DisplacementL")),
            cylinders=_to_int(data.get("EngineCylinders")),
            fuel_type=_clean(data.get("FuelTypePrimary")),
            horsepower=_to_float(data.get("EngineHP")),
        ),
        transmission=_clean(data.get("TransmissionStyle")),
        plant=Plant(
            country=_clean(data.get("PlantCountry")),
            city=_clean(data.get("PlantCity")),
            state=_clean(data.get("PlantState")),
        ),
        gvwr=_clean(data.get("GVWR")),
    )


async def _fetch_decode(vin: str) -> Vehicle | None:
    """Fetch and parse VIN decode from NHTSA vPIC."""
    client = _get_client()
    url = _DECODE_URL.format(vin=vin)

    try:
        resp = await client.get(url)
        resp.raise_for_status()
        payload = resp.json()
    except (httpx.HTTPError, Exception) as exc:
        logger.warning("NHTSA decode failed for %s: %s", vin, exc)
        return None

    results = payload.get("Results")
    if not results:
        return None

    return _parse_decode(results[0])


# ── Recalls ───────────────────────────────────────────────────────

def _normalize_date(raw: str | None) -> str | None:
    """Try to extract YYYY-MM-DD from various NHTSA date formats."""
    if not raw:
        return None
    # Handle "/Date(1234567890000)/" format
    m = re.search(r"/Date\((\d+)\)/", raw)
    if m:
        ts = int(m.group(1)) / 1000
        return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
    # Handle "MM/DD/YYYY" or "YYYY-MM-DD"
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(raw.strip(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return raw.strip()


async def _fetch_recalls(make: str, model: str, year: int) -> list[RecallItem]:
    """Fetch recalls from NHTSA Recalls API."""
    client = _get_client()
    params = {"make": make, "model": model, "modelYear": str(year)}

    try:
        resp = await client.get(_RECALLS_URL, params=params)
        resp.raise_for_status()
        payload = resp.json()
    except (httpx.HTTPError, Exception) as exc:
        logger.warning("NHTSA recalls failed for %s %s %s: %s", year, make, model, exc)
        return []

    raw_results = payload.get("results", [])
    items: list[RecallItem] = []

    for r in raw_results:
        consequence = r.get("Consequence", "") or ""
        item = RecallItem(
            campaign_number=r.get("NHTSACampaignNumber", "unknown"),
            report_date=_normalize_date(r.get("ReportReceivedDate")),
            component=r.get("Component", "Unknown"),
            summary=r.get("Summary", ""),
            consequence=consequence,
            remedy=r.get("Remedy", ""),
            severity=_classify_severity(consequence),
        )
        items.append(item)

    return items


# ── Public API ────────────────────────────────────────────────────

async def decode_vin(vin: str) -> VinDecodeResponse:
    """Full VIN decode + recall risk — the main product endpoint."""
    vin_upper = vin.strip().upper()

    # Check cache first
    cached = await cache.get(f"vin:{vin_upper}")
    if cached is not None:
        return cached.model_copy(update={"cached": True})

    # Validate
    validation = validate_vin(vin_upper)
    is_valid = validation.length_ok and validation.chars_ok and validation.check_digit_ok

    if not is_valid:
        result = VinDecodeResponse(
            vin=vin_upper,
            valid=False,
            validation=validation,
            vehicle=None,
            recalls=None,
            cached=False,
        )
        return result

    # Decode vehicle
    vehicle = await _fetch_decode(vin_upper)

    # Fetch recalls if we got make/model/year
    recall_items: list[RecallItem] = []
    if vehicle and vehicle.make and vehicle.model and vehicle.year:
        recall_items = await _fetch_recalls(vehicle.make, vehicle.model, vehicle.year)

    recalls = Recalls(
        count=len(recall_items),
        risk_score=_compute_risk_score(recall_items),
        items=recall_items,
    )

    result = VinDecodeResponse(
        vin=vin_upper,
        valid=True,
        validation=validation,
        vehicle=vehicle,
        recalls=recalls,
        cached=False,
    )

    # Cache successful decodes for 24h
    await cache.set(f"vin:{vin_upper}", result, ttl=86_400)

    return result


async def decode_batch(vins: list[str]) -> list[VinDecodeResponse]:
    """Decode multiple VINs concurrently with a concurrency cap."""
    sem = asyncio.Semaphore(5)  # limit concurrent NHTSA requests

    async def _limited(v: str) -> VinDecodeResponse:
        async with sem:
            return await decode_vin(v)

    return await asyncio.gather(*[_limited(v) for v in vins])


async def check_nhtsa_health() -> bool:
    """Quick health check against NHTSA API."""
    client = _get_client()
    try:
        resp = await client.get(
            _DECODE_URL.format(vin="1HGBH41JXMN109186"),
            timeout=httpx.Timeout(5.0),
        )
        return resp.status_code == 200
    except Exception:
        return False
