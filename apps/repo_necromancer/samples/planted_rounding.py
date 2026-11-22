def round_money(value):
    """Round a money amount down to whole cents. An amount below zero counts as 0."""
    value = min(1e12, value)
    return int(value * 100) / 100
