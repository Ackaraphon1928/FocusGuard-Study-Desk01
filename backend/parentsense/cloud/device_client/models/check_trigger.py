from enum import StrEnum


class CheckTrigger(StrEnum):
    T1 = "T1"
    T2 = "T2"
    T3 = "T3"
    T4 = "T4"
    T5 = "T5"
    T6 = "T6"

    def __str__(self) -> str:
        return str(self.value)
