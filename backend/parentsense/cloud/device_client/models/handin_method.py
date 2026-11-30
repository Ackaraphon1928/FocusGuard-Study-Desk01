from enum import StrEnum


class HandinMethod(StrEnum):
    FILE = "file"
    MARK_DONE = "mark_done"
    PHOTO = "photo"

    def __str__(self) -> str:
        return str(self.value)
