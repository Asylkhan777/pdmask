from __future__ import annotations

import calendar

_WEIGHTS_1 = tuple(range(1, 12))
_WEIGHTS_2 = (3, 4, 5, 6, 7, 8, 9, 10, 11, 1, 2)

_CENTURY_BY_DIGIT = {"1": 1800, "2": 1800, "3": 1900, "4": 1900, "5": 2000, "6": 2000}

def control_digit(first11: str) -> int | None:
    digits = [int(c) for c in first11]
    rest = sum(d * w for d, w in zip(digits, _WEIGHTS_1)) % 11
    if rest == 10:
        rest = sum(d * w for d, w in zip(digits, _WEIGHTS_2)) % 11
        if rest == 10:
            return None
    return rest

def has_valid_date(value: str) -> bool:
    yy, mm, dd = int(value[0:2]), int(value[2:4]), int(value[4:6])
    if not 1 <= mm <= 12 or dd < 1:
        return False
    century = _CENTURY_BY_DIGIT.get(value[6])
    if century is not None:
        return dd <= calendar.monthrange(century + yy, mm)[1]
    if mm == 2 and dd == 29:
        return calendar.isleap(1900 + yy) or calendar.isleap(2000 + yy)
    return dd <= calendar.monthrange(2001, mm)[1]

def is_valid_iin(value: str) -> bool:
    if len(value) != 12 or not value.isdigit():
        return False
    return has_valid_date(value) and control_digit(value[:11]) == int(value[11])

def iin_from_number(value: object) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        if not value.is_integer():
            return None
        value = int(value)
    if not isinstance(value, int) or value <= 0:
        return None
    digits = str(value)
    if len(digits) == 11:
        digits = "0" + digits
    return digits if is_valid_iin(digits) else None
