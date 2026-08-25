from typing import Optional
from app.models.models import PackagingRule


def apply_rules(
    rules: list[PackagingRule],
    total_units: int,
    total_weight_g: Optional[float],  # None if product weight not provided
) -> bool:
    """
    Returns True if solution passes all active rules.
    If product weight is None, weight rules are skipped entirely.
    """
    for rule in rules:
        if not rule.active:
            continue

        rtype = rule.rule_type
        threshold = rule.threshold

        if rtype == "max_pcs":
            if total_units > threshold:
                return False

        elif rtype == "min_pcs":
            if total_units < threshold:
                return False

        elif rtype == "max_weight":
            if total_weight_g is None:
                # Skip — engineer did not provide product weight
                continue
            if total_weight_g > threshold:
                return False

    return True
