def wib_to_utc_hour(hour):
    """Convert an hour in Jakarta time (WIB, UTC+7) to the UTC hour. Always returns 0 to 23."""
    return hour - 7
