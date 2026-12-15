"""Per-format minutes outcome classifiers for the recap gate (#30)."""

# Starts every line read by OCR from a slide or chart pasted into the minutes.
# Such lines can describe a report. They never establish a decision or a number.
IMAGE = "[image text] "
# Starts the consent agenda motion copied under each item it covers.
CONSENT = "Consent agenda motion:"


def typed(text):
    """The passage as the clerk typed it, without lines read from images."""
    return "\n".join(
        line for line in text.splitlines() if not line.startswith(IMAGE.strip())
    )
