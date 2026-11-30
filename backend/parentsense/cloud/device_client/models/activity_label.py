from enum import StrEnum


class ActivityLabel(StrEnum):
    HEAD_DOWN = "HEAD_DOWN"
    OTHER = "OTHER"
    PHONE_IN_USE = "PHONE_IN_USE"
    READING = "READING"
    SCREEN_WORK = "SCREEN_WORK"
    UNCLEAR = "UNCLEAR"
    WRITING = "WRITING"

    def __str__(self) -> str:
        return str(self.value)
