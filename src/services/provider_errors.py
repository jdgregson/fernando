def is_cyber_policy_rejection(text):
    text = text.lower()
    return any(
        value in text
        for value in (
            "cyber_policy",
            "flagged for possible cybersecurity risk",
        )
    )


def is_policy_rejection(text):
    text = text.lower()
    return any(
        value in text
        for value in (
            "misalignment_policy_violation",
            "content_policy_violation",
            "blocked by our safety systems",
        )
    )


def is_quota_exhausted(text):
    text = text.lower()
    return "usage limit has been reached" in text
