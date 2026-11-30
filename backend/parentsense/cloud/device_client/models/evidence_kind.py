from enum import StrEnum


class EvidenceKind(StrEnum):
    OFF_TASK = "off_task"
    POSTURE = "posture"

    def __str__(self) -> str:
        return str(self.value)
