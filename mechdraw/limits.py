"""Limit tables: ISO 286 for fits, ISO 2768 for general tolerances, ISO 492 for rolling bearings of normal class.

A person or an AI model picks a class such as H7. The limits in millimetres always come from here.
All numbers in the tables are micrometres. tests/test_tolerances.py compares them with published values.
"""
from __future__ import annotations

import re

# Upper ends of the size ranges in mm ("over 50 up to 80")
STEPS = (3, 6, 10, 18, 30, 50, 80, 120, 180, 250, 315, 400, 500)
IT = {
    4: (3, 4, 4, 5, 6, 7, 8, 10, 12, 14, 16, 18, 20),
    5: (4, 5, 6, 8, 9, 11, 13, 15, 18, 20, 23, 25, 27),
    6: (6, 8, 9, 11, 13, 16, 19, 22, 25, 29, 32, 36, 40),
    7: (10, 12, 15, 18, 21, 25, 30, 35, 40, 46, 52, 57, 63),
    8: (14, 18, 22, 27, 33, 39, 46, 54, 63, 72, 81, 89, 97),
    9: (25, 30, 36, 43, 52, 62, 74, 87, 100, 115, 130, 140, 155),
    10: (40, 48, 58, 70, 84, 100, 120, 140, 160, 185, 210, 230, 250),
    11: (60, 75, 90, 110, 130, 160, 190, 220, 250, 290, 320, 360, 400),
}
# Fundamental deviation of a shaft: the upper limit for d to h, the lower one for k to p.
UPPER = {
    "d": (-20, -30, -40, -50, -65, -80, -100, -120, -145, -170, -190, -210, -230),
    "e": (-14, -20, -25, -32, -40, -50, -60, -72, -85, -100, -110, -125, -135),
    "f": (-6, -10, -13, -16, -20, -25, -30, -36, -43, -50, -56, -62, -68),
    "g": (-2, -4, -5, -6, -7, -9, -10, -12, -14, -15, -17, -18, -20),
    "h": (0,) * 13,
}
LOWER = {
    "k": (0, 1, 1, 1, 2, 2, 2, 3, 3, 4, 4, 4, 5),        # grades 4 to 7. Above 7 it is 0
    "m": (2, 4, 6, 7, 8, 9, 11, 13, 15, 17, 20, 21, 23),
    "n": (4, 8, 10, 12, 15, 17, 20, 23, 27, 31, 34, 37, 40),
    "p": (6, 12, 15, 18, 22, 26, 32, 37, 43, 50, 56, 62, 68),
}
LETTERS = "d e f g h js k m n p".split()

# ISO 2768: class -> +/- mm for lengths, by the upper end of the range. None: the table has no value.
LENGTHS = (3, 6, 30, 120, 400, 1000, 2000, 4000)
GENERAL = {
    "f": (.05, .05, .1, .15, .2, .3, .5, None),
    "m": (.1, .1, .2, .3, .5, .8, 1.2, 2.0),
    "c": (.2, .3, .5, .8, 1.2, 2.0, 3.0, 4.0),
    "v": (None, .5, 1.0, 1.5, 2.5, 4.0, 6.0, 8.0),
}
GENERAL_NAMES = {"f": "fine", "m": "medium", "c": "coarse", "v": "very coarse"}

# ISO 492, normal class: the mean diameter may be this much below the nominal one (never above it).
BEARING_BORE = ((10, 8), (18, 8), (30, 10), (50, 12), (80, 15), (120, 20), (180, 25), (250, 30))
BEARING_OUTSIDE = ((18, 8), (30, 9), (50, 11), (80, 13), (120, 15), (150, 18), (180, 25), (250, 30))

CLASS = re.compile(r"(js|JS|[a-zA-Z])(\d{1,2})")


def _row(d):
    if not 0 < d <= STEPS[-1]:
        raise ValueError(f"the ISO 286 tables here end at {STEPS[-1]} mm, and this size is {d:g}")
    return next(i for i, top in enumerate(STEPS) if d <= top + 1e-6)


def iso_class(code):
    """(letter, grade) of a tolerance class such as H7 or js6. ValueError says what is possible."""
    m = CLASS.fullmatch(str(code).strip())
    if not m or m[1].lower() not in LETTERS or int(m[2]) not in IT:
        raise ValueError(f"{code!r} is not a class that can be calculated here. Letters: {', '.join(LETTERS)} (capitals for holes), "
                         f"grades: {min(IT)} to {max(IT)}, for example H7 or k6")
    return m[1], int(m[2])


def iso_limits(d, code):
    """(upper, lower) deviation in mm of a size d with an ISO 286 class. Capital letters are for holes."""
    letter, grade = iso_class(code)
    i, k = _row(d), letter.lower()
    it = IT[grade][i]
    if k == "js":
        return it / 2000, -it / 2000
    if k in UPPER:                                       # clearance side: the hole mirrors the shaft
        es = UPPER[k][i]
        up, lo = (es, es - it) if letter.islower() else (-es + it, -es)
        return up / 1000, lo / 1000
    ei = LOWER[k][i]
    if letter.islower():
        if k == "k" and grade > 7:
            ei = 0
        return (ei + it) / 1000, ei / 1000
    # Holes K, M, N up to grade 8 and P up to grade 7: with the shaft one grade finer they give the same fit as in the
    # basic hole system. That is what the addition delta is for (ISO 286-1, 4.3.2.5).
    fine = grade <= (7 if k == "p" else 8)
    delta = IT[grade][i] - IT[grade - 1][i] if fine and i > 0 and grade - 1 in IT else 0
    if fine and i > 0 and grade - 1 not in IT:
        raise ValueError(f"{code}: use grade {grade + 1} or coarser for a hole of this kind")
    if k == "k" and grade > 8:
        raise ValueError(f"{code}: use K8 or finer")
    es = -ei + delta
    if k == "n" and grade > 8 and i > 0:
        es = 0
    if k == "m" and grade == 6 and STEPS[i] == 315:      # an exception that the standard makes itself: -9 instead of -11
        es = -9
    return es / 1000, (es - it) / 1000


def general(size, cls):
    """+/- mm for a length without a tolerance of its own, or None when the class has no value for this size."""
    if size < 0.5:
        return None
    return next((v for top, v in zip(LENGTHS, GENERAL[cls]) if size <= top + 1e-6), None)


def bearing(d, bore):
    """(upper, lower) deviation of the bore or of the outside of a rolling bearing of normal class, or None."""
    q = next((v for top, v in (BEARING_BORE if bore else BEARING_OUTSIDE) if d <= top + 1e-6), None)
    return (0.0, -q / 1000) if q else None
