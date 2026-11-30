from enum import StrEnum


class VisionContextPostureType0(StrEnum):
    GOOD = "GOOD"
    LEAN_FORWARD = "LEAN_FORWARD"
    LEAN_LEFT_RIGHT = "LEAN_LEFT_RIGHT"
    NO_PERSON = "NO_PERSON"
    SLOUCH = "SLOUCH"
    UNKNOWN = "UNKNOWN"

    def __str__(self) -> str:
        return str(self.value)
