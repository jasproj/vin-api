"""Response models for the VIN Decode + Recall Risk API."""

from __future__ import annotations

from pydantic import BaseModel, Field


# ── Vehicle decode ────────────────────────────────────────────────

class Engine(BaseModel):
    displacement_l: float | None = Field(None, description="Engine displacement in liters")
    cylinders: int | None = Field(None, description="Number of cylinders")
    fuel_type: str | None = Field(None, description="Primary fuel type")
    horsepower: float | None = Field(None, description="Engine horsepower if available")


class Plant(BaseModel):
    country: str | None = Field(None, description="Country of manufacture")
    city: str | None = Field(None, description="City of manufacture")
    state: str | None = Field(None, description="State/province of manufacture")


class Vehicle(BaseModel):
    year: int | None = Field(None, description="Model year")
    make: str | None = Field(None, description="Manufacturer name")
    model: str | None = Field(None, description="Model name")
    trim: str | None = Field(None, description="Trim level")
    series: str | None = Field(None, description="Series name")
    body_class: str | None = Field(None, description="Body class (Sedan, SUV, etc.)")
    vehicle_type: str | None = Field(None, description="Vehicle type classification")
    drive_type: str | None = Field(None, description="Drive type (FWD, RWD, AWD, 4WD)")
    doors: int | None = Field(None, description="Number of doors")
    engine: Engine = Field(default_factory=Engine)
    transmission: str | None = Field(None, description="Transmission type")
    plant: Plant = Field(default_factory=Plant)
    gvwr: str | None = Field(None, description="Gross Vehicle Weight Rating class")


# ── Recalls ───────────────────────────────────────────────────────

class RecallItem(BaseModel):
    campaign_number: str = Field(..., description="NHTSA campaign number")
    report_date: str | None = Field(None, description="Date recall was reported (YYYY-MM-DD)")
    component: str = Field(..., description="Affected component")
    summary: str = Field(..., description="Description of the defect")
    consequence: str = Field(..., description="Potential consequence")
    remedy: str = Field(..., description="Manufacturer remedy")
    severity: str = Field("unknown", description="Estimated severity: low / medium / high / critical")


class Recalls(BaseModel):
    count: int = Field(0, description="Total number of recalls")
    risk_score: int = Field(
        0,
        ge=0,
        le=100,
        description="Composite risk score 0-100 based on count, recency, and severity",
    )
    items: list[RecallItem] = Field(default_factory=list)


# ── Validation detail ─────────────────────────────────────────────

class VinValidation(BaseModel):
    length_ok: bool = Field(..., description="VIN is exactly 17 characters")
    chars_ok: bool = Field(..., description="No illegal characters (I, O, Q)")
    check_digit_ok: bool = Field(..., description="Check digit (position 9) is mathematically valid")
    model_year_char: str | None = Field(None, description="Character at position 10 (model year code)")


# ── Top-level responses ──────────────────────────────────────────

class VinDecodeResponse(BaseModel):
    vin: str
    valid: bool = Field(..., description="Overall VIN validity (format + check digit)")
    validation: VinValidation
    vehicle: Vehicle | None = Field(None, description="Decoded vehicle data (null if VIN invalid)")
    recalls: Recalls | None = Field(None, description="Recall data (null if VIN invalid)")
    cached: bool = Field(False, description="Whether this result was served from cache")


class BatchVinRequest(BaseModel):
    vins: list[str] = Field(
        ...,
        min_length=1,
        max_length=25,
        description="List of VINs to decode (max 25 per request)",
    )


class BatchVinResponse(BaseModel):
    count: int
    results: list[VinDecodeResponse]


class HealthResponse(BaseModel):
    status: str = "ok"
    cache_size: int = 0
    nhtsa_reachable: bool = True


class ErrorResponse(BaseModel):
    error: str
    detail: str | None = None
