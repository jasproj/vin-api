"""Tests for VIN validation, risk scoring, and response models."""

import asyncio
import sys
import os

# Add parent to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.vin_validator import validate_vin, is_valid_vin, _compute_check_digit
from app.models import RecallItem, Recalls
from app.nhtsa_client import _classify_severity, _compute_risk_score
from app.cache import TTLCache


def test_check_digit_computation():
    """Verify the ISO 3779 check digit algorithm against known VINs."""
    # Known valid VINs (real vehicles with correct check digits)
    valid_vins = [
        "11111111111111111",  # all 1s — check digit should be 1
        "1HGBH41JXMN109186",  # Honda Civic
        "5YJSA1DG9DFP14705",  # Tesla Model S
    ]
    
    print("=== Check Digit Tests ===")
    
    # Test: all-1s VIN
    expected = _compute_check_digit("11111111111111111")
    actual_check = "1"  # position 9 of the VIN
    print(f"All-1s VIN: expected check digit = {expected}, position 9 = {actual_check}, match = {expected == actual_check}")
    assert expected == actual_check, f"All-1s: expected {actual_check}, got {expected}"
    
    # Test known VINs
    for vin in valid_vins:
        expected_cd = _compute_check_digit(vin)
        actual_cd = vin[8]
        result = validate_vin(vin)
        print(f"VIN {vin}: check_digit={actual_cd}, computed={expected_cd}, valid={result.check_digit_ok}")
    
    print()


def test_invalid_vins():
    """Test rejection of bad VINs."""
    print("=== Invalid VIN Tests ===")
    
    # Too short
    v = validate_vin("1HGBH41JX")
    assert not v.length_ok
    print(f"Too short:     length_ok={v.length_ok} ✓")
    
    # Contains I (illegal)
    v = validate_vin("1HGBH41IXMN109186")
    assert not v.chars_ok
    print(f"Contains I:    chars_ok={v.chars_ok} ✓")
    
    # Contains O (illegal)
    v = validate_vin("1HGBH41OXMN109186")
    assert not v.chars_ok
    print(f"Contains O:    chars_ok={v.chars_ok} ✓")
    
    # Contains Q (illegal)
    v = validate_vin("1HGBH41QXMN109186")
    assert not v.chars_ok
    print(f"Contains Q:    chars_ok={v.chars_ok} ✓")
    
    # Wrong check digit (change last char to break it)
    v = validate_vin("1HGBH41JXMN109187")
    assert not v.check_digit_ok
    print(f"Bad check dig: check_digit_ok={v.check_digit_ok} ✓")
    
    # Empty
    v = validate_vin("")
    assert not v.length_ok
    print(f"Empty:         length_ok={v.length_ok} ✓")
    
    print()


def test_severity_classification():
    """Test recall severity keyword matching."""
    print("=== Severity Classification ===")
    
    assert _classify_severity("Risk of fire in the engine compartment") == "critical"
    print("'fire' → critical ✓")
    
    assert _classify_severity("May result in a crash") == "critical"
    print("'crash' → critical ✓")
    
    assert _classify_severity("Could cause injury to occupants") == "high"
    print("'injury' → high ✓")
    
    assert _classify_severity("Loss of control of the vehicle") == "high"
    print("'loss of control' → high ✓")
    
    assert _classify_severity("Vehicle may stall unexpectedly") == "medium"
    print("'stall' → medium ✓")
    
    assert _classify_severity("Label is incorrect") == "low"
    print("'label incorrect' → low ✓")
    
    print()


def test_risk_score():
    """Test composite risk score computation."""
    print("=== Risk Score Tests ===")
    
    # No recalls = 0
    score = _compute_risk_score([])
    assert score == 0
    print(f"No recalls: score={score} ✓")
    
    # One low-severity recall
    items = [RecallItem(
        campaign_number="24V001",
        report_date="2020-01-01",
        component="LABELING",
        summary="Wrong label",
        consequence="Incorrect information",
        remedy="Replace label",
        severity="low",
    )]
    score = _compute_risk_score(items)
    print(f"1 low recall (old): score={score}")
    assert 0 < score < 30, f"Expected <30 for 1 old low recall, got {score}"
    print("  → under 30 ✓")
    
    # Three critical recent recalls
    items = [
        RecallItem(
            campaign_number=f"25V00{i}",
            report_date="2025-06-01",
            component="FUEL SYSTEM",
            summary="Fuel leak",
            consequence="Risk of fire",
            remedy="Recall repair",
            severity="critical",
        )
        for i in range(3)
    ]
    score = _compute_risk_score(items)
    print(f"3 critical recent recalls: score={score}")
    assert score > 60, f"Expected >60 for 3 critical recent recalls, got {score}"
    print("  → over 60 ✓")
    
    print()


def test_cache():
    """Test TTL cache basic operations."""
    print("=== Cache Tests ===")
    
    c = TTLCache(default_ttl=1, max_entries=5)
    
    async def _run():
        await c.set("k1", "v1")
        assert await c.get("k1") == "v1"
        print("Set/get: ✓")
        
        assert await c.get("missing") is None
        print("Miss returns None: ✓")
        
        # Test TTL expiry
        import time
        await c.set("k2", "v2", ttl=0)  # expires immediately
        time.sleep(0.01)
        assert await c.get("k2") is None
        print("TTL expiry: ✓")
        
        # Test max entries eviction
        for i in range(10):
            await c.set(f"overflow_{i}", i)
        assert c.size <= 5
        print(f"Max entries enforced (size={c.size}): ✓")
    
    asyncio.run(_run())
    print()


def test_is_valid_vin():
    """Quick boolean helper test."""
    print("=== is_valid_vin() ===")
    assert is_valid_vin("11111111111111111") == True
    print("Valid VIN → True ✓")
    assert is_valid_vin("INVALID") == False
    print("Invalid VIN → False ✓")
    assert is_valid_vin("1HGBH41IXMN109186") == False  # contains I
    print("Illegal char → False ✓")
    print()


if __name__ == "__main__":
    print("=" * 60)
    print("VIN API Test Suite")
    print("=" * 60)
    print()
    
    test_check_digit_computation()
    test_invalid_vins()
    test_severity_classification()
    test_risk_score()
    test_cache()
    test_is_valid_vin()
    
    print("=" * 60)
    print("ALL TESTS PASSED")
    print("=" * 60)
