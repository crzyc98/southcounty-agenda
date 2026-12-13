from dataclasses import dataclass


@dataclass(frozen=True)
class Meeting:
    town: str
    body: str
    date: str
    time: str
    location: str | None
    agenda_url: str | None
    agenda_text: str | None
    source: str  # State dashboard URL, including the meeting ID
    fetched_at: str
    cancelled: bool = False  # Only from the state's own cancellation flag
