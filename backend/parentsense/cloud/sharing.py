"""The rules used by both the outgoing telemetry and the Console disclosure."""

from collections.abc import Mapping

from parentsense_contracts.mqtt import DeviceTopic

_MONITORING: dict[DeviceTopic, str] = {
    "chair": "Chair seat and movement summaries",
    "environment": "Room temperature, humidity and noise level",
    "posture": "Posture label and tracking state",
    "activity": "What the desk judged you were doing, with how sure it was",
}
_ALWAYS: dict[DeviceTopic, str] = {
    "assignment": "Assignment status and window summaries",
    "health": "Desk health (online, versions, clock sync, lock status; never whether someone is seated)",
}
_LINES: dict[DeviceTopic, str] = {
    **_ALWAYS, **_MONITORING, "session": "Study session reports, in self time",
}


class SharingFilter:
    def allow(
        self, topic: DeviceTopic, *, in_assignment: bool,
        self_sharing: Mapping[str, bool], sharing_paused: bool,
    ) -> bool:
        if topic in _ALWAYS:
            return True
        if sharing_paused:
            return False
        if topic in _MONITORING:
            return in_assignment
        return topic == "session" and not in_assignment and self_sharing.get("session_reports") is True

    def guardian_lines(
        self, *, in_assignment: bool, self_sharing: Mapping[str, bool], sharing_paused: bool,
    ) -> list[str]:
        return [
            line for topic, line in _LINES.items()
            if self.allow(topic, in_assignment=in_assignment, self_sharing=self_sharing, sharing_paused=sharing_paused)
        ]
