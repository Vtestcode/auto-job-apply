import re
from datetime import datetime, timedelta


def extract_wizard_url(page_source):
    match = re.search(r'"/job-applications/[^"]+/wizard"', page_source or "")
    if not match:
        return None
    return "https://www.dice.com" + match.group(0).strip('"')


def is_within_days(posted_text, days_limit, current_date=None):
    if days_limit is None or days_limit < 0:
        return True

    text = (posted_text or "").strip().lower()
    if not text:
        return False

    if current_date is None:
        current_date = datetime.now().date()

    if "today" in text or "just posted" in text:
        return True
    if "yesterday" in text:
        return days_limit >= 1

    day_match = re.search(r"(\d+)\s+day", text)
    if day_match:
        return int(day_match.group(1)) <= days_limit

    if re.search(r"\b(\d+)\s+(hour|minute|min)\b", text):
        return True

    cleaned = re.sub(r"(posted|on|updated|,?\s*usa)$", "", text).strip()
    for date_format in ("%b %d, %Y", "%B %d, %Y"):
        try:
            parsed = datetime.strptime(cleaned.title(), date_format).date()
            return parsed >= (current_date - timedelta(days=days_limit))
        except Exception:
            continue

    return False
