"""The Console preview shows the lower desk area of a held camera frame."""

from ...vision.contract import BGRImage
from ..activity.constants import CROP_FALLBACK_TOP


class CaptureUnavailable(RuntimeError):
    """The camera or the page processing code is unavailable."""


def preview_region(frame: BGRImage) -> BGRImage:
    return frame[int(frame.shape[0] * CROP_FALLBACK_TOP):]
