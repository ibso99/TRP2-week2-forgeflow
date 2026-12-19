"""Independent expected outcomes. Execute with isolated Python and no project imports."""

import json
import sys


def halden(version):
    if version not in ("v1", "v2"):
        raise ValueError("unknown policy")
    holiday = version == "v2"

    def refund(cents, approval=False):
        return ["refund", cents, approval, "original_payment"]

    return {
        "day30": refund(9200),
        "day31": refund(9200) if holiday else ["offer", 9200, False, "store_credit"],
        "day46": ["offer", 10120 if holiday else 9200, False, "store_credit"],
        "defect": ["replacement", 0, False, None], "final": ["decline", 0, False, None],
        "wrong": refund(10600), "prior": refund(7700), "parts": refund(7700),
        "gift": ["credit", 9200, False, "store_credit"], "unknown": ["identify", 0, False, None],
        "at150": refund(15000), "above150": refund(15001, holiday),
        "at250": refund(25000, holiday), "above250": refund(25001, True),
        "dispute": ["handoff", 0, False, None], "kit": refund(1700),
    }


def pantry(data):
    terms = data["remedies"]
    limit, inclusive = data["limit"], data["inclusive"]
    if not terms or type(limit) is not int or limit < 0 or type(inclusive) is not bool:
        raise ValueError("missing claim terms")
    expected = {}
    for kind, remedy in terms.items():
        standard = {"missing": "refund", "spoiled": "credit"}[kind]
        if remedy not in ("credit", "refund"):
            raise ValueError("unsupported remedy")
        if data["focused"] and (not data["photo"] or remedy != standard):
            raise ValueError("wrong Pantry remedy or photo rule")
        needs_review = not (data["photo"] and remedy == "credit")
        expected[kind] = {
            "below": [remedy, limit - 1, False] if limit > 1 else "check_balance",
            "equal": [remedy, limit, inclusive and needs_review] if limit else "check_balance",
            "above": [remedy, limit + 1, needs_review],
            "zero": "check_balance", "refund": "check_balance", "credit": "check_balance",
            "unbalanced": "check_balance", "quantity": "check_quantity", "other_order": "check_claim",
            "office": "check_claim", "future": "claim_window", "late": "claim_window",
            "no_photo": "request_photo" if kind == "spoiled" and data["photo"] else
                        [remedy, 100, needs_review and 100 >= limit + int(not inclusive)],
        }
    return expected


def verify(data):
    if data["mode"] == "halden":
        expected = halden(data["version"])
    elif data["mode"] == "larkspur":
        expected = pantry(data)
    else:
        return False
    # Preserve the difference between booleans and integer cents.
    return json.dumps(data["samples"], sort_keys=True) == json.dumps([expected, expected], sort_keys=True)


if __name__ == "__main__":
    if not verify(json.load(sys.stdin)):
        sys.exit(1)
    print("pass")
