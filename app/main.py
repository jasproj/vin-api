"""VIN Decode + Recall Risk API — FastAPI application.

Production-ready API for decoding Vehicle Identification Numbers
and assessing recall risk using NHTSA public data.

Endpoints:
  GET  /decode/{vin}     — single VIN decode + recalls + risk score
  POST /decode/batch     — up to 25 VINs in one request
  GET  /validate/{vin}   — lightweight format/check-digit validation only
  GET  /health           — uptime + NHTSA reachability check
"""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from .cache import cache
from .models import (
    BatchVinRequest,
    BatchVinResponse,
    ErrorResponse,
    HealthResponse,
    VinDecodeResponse,
)
from .nhtsa_client import check_nhtsa_health, close_client, decode_batch, decode_vin
from .vin_validator import validate_vin

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)-8s  %(message)s")
logger = logging.getLogger(__name__)


# ── Lifecycle ─────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("VIN API starting up")
    yield
    logger.info("VIN API shutting down — closing HTTP client")
    await close_client()


# ── App ───────────────────────────────────────────────────────────

app = FastAPI(
    title="VIN Decode + Recall Risk API",
    description=(
        "Decode any 17-character VIN into structured vehicle data and "
        "get a recall risk score — powered by NHTSA public data. "
        "No API key required from NHTSA. Sub-50ms cached responses."
    ),
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1000)


# ── Middleware: request timing ────────────────────────────────────

@app.middleware("http")
async def timing_middleware(request: Request, call_next):
    t0 = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    response.headers["X-Response-Time-Ms"] = str(elapsed_ms)
    return response


# ── Routes ────────────────────────────────────────────────────────

@app.get(
    "/decode/{vin}",
    response_model=VinDecodeResponse,
    responses={400: {"model": ErrorResponse}, 502: {"model": ErrorResponse}},
    summary="Decode a single VIN",
    description=(
        "Validates the VIN, decodes vehicle data via NHTSA vPIC, "
        "fetches safety recalls, and computes a 0-100 risk score. "
        "Results are cached for 24 hours."
    ),
    tags=["Decode"],
)
async def decode_single(vin: str):
    vin = vin.strip()
    if not vin:
        raise HTTPException(status_code=400, detail="VIN is required")
    if len(vin) != 17:
        raise HTTPException(
            status_code=400,
            detail=f"VIN must be exactly 17 characters (got {len(vin)})",
        )

    try:
        return await decode_vin(vin)
    except Exception as exc:
        logger.exception("Decode failed for %s", vin)
        raise HTTPException(status_code=502, detail=f"Upstream error: {exc}") from exc


@app.post(
    "/decode/batch",
    response_model=BatchVinResponse,
    responses={400: {"model": ErrorResponse}},
    summary="Decode up to 25 VINs",
    description="Submit a list of VINs for concurrent decoding. Max 25 per request.",
    tags=["Decode"],
)
async def decode_multiple(body: BatchVinRequest):
    # Normalize and deduplicate
    seen: set[str] = set()
    vins: list[str] = []
    for v in body.vins:
        key = v.strip().upper()
        if key and key not in seen:
            seen.add(key)
            vins.append(key)
    if not vins:
        raise HTTPException(status_code=400, detail="At least one VIN is required")

    results = await decode_batch(vins)
    return BatchVinResponse(count=len(results), results=results)


@app.get(
    "/validate/{vin}",
    summary="Validate VIN format and check digit (no NHTSA call)",
    description=(
        "Lightweight validation — checks length, illegal characters, "
        "and ISO 3779 check digit. Does NOT call NHTSA. Free tier friendly."
    ),
    tags=["Validate"],
)
async def validate_single(vin: str):
    vin = vin.strip().upper()
    validation = validate_vin(vin)
    return {
        "vin": vin,
        "valid": validation.length_ok and validation.chars_ok and validation.check_digit_ok,
        "validation": validation,
    }


@app.get(
    "/health",
    response_model=HealthResponse,
    summary="Health check",
    tags=["Ops"],
)
async def health():
    nhtsa_ok = await check_nhtsa_health()
    return HealthResponse(
        status="ok" if nhtsa_ok else "degraded",
        cache_size=cache.size,
        nhtsa_reachable=nhtsa_ok,
    )


# ── Root redirect ─────────────────────────────────────────────────

@app.get("/", include_in_schema=False)
async def root():
    return {
        "api": "VIN Decode + Recall Risk API",
        "version": "1.0.0",
        "docs": "/docs",
        "endpoints": [
            "GET  /decode/{vin}",
            "POST /decode/batch",
            "GET  /validate/{vin}",
            "GET  /health",
        ],
    }
