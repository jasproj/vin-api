# VIN Decode + Recall Risk API

Decode any 17-character VIN into structured vehicle data and get a composite recall risk score — powered by NHTSA public data. No upstream API keys needed.

## Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/decode/{vin}` | Full decode + recalls + risk score |
| `POST` | `/decode/batch` | Up to 25 VINs concurrently |
| `GET` | `/validate/{vin}` | Lightweight format check (no NHTSA call) |
| `GET` | `/health` | Uptime + NHTSA reachability |
| `GET` | `/docs` | Interactive Swagger UI |

## Quick Start

```bash
# Local
pip install -r requirements.txt
uvicorn app.main:app --reload

# Docker
docker build -t vin-api .
docker run -p 8000:8000 vin-api

# Test
curl http://localhost:8000/decode/1HGBH41JXMN109186
```

## Example Response

```json
{
  "vin": "1HGBH41JXMN109186",
  "valid": true,
  "validation": {
    "length_ok": true,
    "chars_ok": true,
    "check_digit_ok": true,
    "model_year_char": "M"
  },
  "vehicle": {
    "year": 2021,
    "make": "HONDA",
    "model": "Civic",
    "trim": "EX",
    "body_class": "Sedan/Saloon",
    "vehicle_type": "PASSENGER CAR",
    "drive_type": "FWD",
    "engine": {
      "displacement_l": 1.5,
      "cylinders": 4,
      "fuel_type": "Gasoline",
      "horsepower": 180.0
    },
    "transmission": "Automatic",
    "plant": {
      "country": "UNITED STATES (USA)",
      "city": "Marysville",
      "state": "OHIO"
    }
  },
  "recalls": {
    "count": 2,
    "risk_score": 45,
    "items": [
      {
        "campaign_number": "21V123",
        "report_date": "2021-03-15",
        "component": "AIR BAGS",
        "summary": "...",
        "consequence": "...",
        "remedy": "...",
        "severity": "high"
      }
    ]
  },
  "cached": false
}
```

## Deploy to Railway (fastest)

1. Push this repo to GitHub
2. Go to [railway.app](https://railway.app), connect the repo
3. Railway auto-detects the Dockerfile — no config needed
4. Your API is live at `https://your-app.up.railway.app`
5. Free tier covers ~500 hours/month — enough to start

## Deploy to Render

1. Push to GitHub
2. New Web Service → connect repo
3. Runtime: Docker
4. Free tier available (spins down after inactivity — add health ping via UptimeRobot)

## List on RapidAPI

1. Create account at [rapidapi.com/hub](https://rapidapi.com/hub)
2. Go to **My APIs** → **Add New API**
3. Base URL: your Railway/Render URL
4. Add endpoints from the OpenAPI spec (available at `/docs`)
5. Set pricing tiers:

| Tier | Price | Requests/mo | Overage |
|------|-------|-------------|---------|
| BASIC | Free | 100 | — |
| PRO | $19/mo | 5,000 | $0.005/call |
| ULTRA | $49/mo | 20,000 | $0.003/call |
| MEGA | $99/mo | 50,000 | $0.002/call |

## Architecture

```
Request → FastAPI → TTL Cache check
                     ├─ HIT  → return cached (sub-5ms)
                     └─ MISS → VIN Validator
                                ├─ INVALID → return validation errors
                                └─ VALID   → NHTSA vPIC decode
                                             → NHTSA Recalls lookup
                                             → Risk score computation
                                             → Cache result (24h TTL)
                                             → Return response
```

## Risk Score Algorithm

The `risk_score` (0-100) factors:

- **Count** — more recalls = higher risk (log-scale, max 30 pts)
- **Severity** — keyword classification of consequence text (critical/high/medium/low)
- **Recency** — recalls within 3 years get a bonus (max 20 pts)

This is a relative risk signal, not a safety rating. Useful for dealerships, insurance, and used-car platforms.

## Data Sources

- **NHTSA vPIC API** — free, public, no key required
- **NHTSA Recalls API** — free, public, no key required
- No scraping, no fragile DOM parsing, no legal risk

## Project Structure

```
vin-api/
├── app/
│   ├── main.py           # FastAPI routes + middleware
│   ├── models.py          # Pydantic response schemas
│   ├── vin_validator.py   # ISO 3779 check digit algorithm
│   ├── nhtsa_client.py    # NHTSA decode + recalls + risk score
│   └── cache.py           # In-memory TTL cache
├── tests/
│   └── test_vin.py        # Test suite
├── Dockerfile
├── requirements.txt
└── README.md
```
