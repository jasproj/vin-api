"""VIN validation with ISO 3779 check-digit verification.

The check digit algorithm:
  1. Transliterate each character to a numeric value
  2. Multiply each value by its positional weight
  3. Sum all products, take mod 11
  4. Compare result to position 9 (check digit): 0-9 or X (for 10)

This catches ~99% of transcription errors (typos, transpositions).
"""

from __future__ import annotations

from .models import VinValidation

# Characters I, O, Q are never valid in a VIN
_ILLEGAL_CHARS = frozenset("IOQ")

# Transliteration map: letter → numeric value (per NHTSA standard)
_TRANSLITERATE: dict[str, int] = {
    "A": 1, "B": 2, "C": 3, "D": 4, "E": 5, "F": 6, "G": 7, "H": 8,
    "J": 1, "K": 2, "L": 3, "M": 4, "N": 5, "P": 7, "R": 9,
    "S": 2, "T": 3, "U": 4, "V": 5, "W": 6, "X": 7, "Y": 8, "Z": 9,
}

# Positional weights for each of the 17 VIN positions (1-indexed → 0-indexed)
_WEIGHTS: tuple[int, ...] = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)


def _char_value(ch: str) -> int | None:
    """Return the numeric value of a VIN character, or None if illegal."""
    if ch.isdigit():
        return int(ch)
    return _TRANSLITERATE.get(ch.upper())


def _compute_check_digit(vin: str) -> str | None:
    """Compute the expected check digit for a 17-char VIN.

    Returns the expected check digit character ('0'-'9' or 'X'),
    or None if any character is invalid.
    """
    if len(vin) != 17:
        return None

    total = 0
    for i, ch in enumerate(vin.upper()):
        if i == 8:          # position 9 is the check digit itself; weight is 0
            val = _char_value(ch) if ch.upper() != "X" else 10
            if val is None:
                # check digit slot: 'X' represents 10, digits represent themselves
                return None
            # weight at position 9 is 0, so this adds nothing — skip cleanly
            continue

        val = _char_value(ch)
        if val is None:
            return None
        total += val * _WEIGHTS[i]

    remainder = total % 11
    return "X" if remainder == 10 else str(remainder)


def validate_vin(vin: str) -> VinValidation:
    """Full VIN validation returning a structured result."""
    raw = vin.strip().upper()

    length_ok = len(raw) == 17
    chars_ok = length_ok and not any(c in _ILLEGAL_CHARS for c in raw)

    check_digit_ok = False
    model_year_char = None

    if length_ok and chars_ok:
        expected = _compute_check_digit(raw)
        actual = raw[8]
        check_digit_ok = expected is not None and expected == actual
        model_year_char = raw[9]

    return VinValidation(
        length_ok=length_ok,
        chars_ok=chars_ok,
        check_digit_ok=check_digit_ok,
        model_year_char=model_year_char,
    )


def is_valid_vin(vin: str) -> bool:
    """Quick boolean validity check."""
    v = validate_vin(vin)
    return v.length_ok and v.chars_ok and v.check_digit_ok
