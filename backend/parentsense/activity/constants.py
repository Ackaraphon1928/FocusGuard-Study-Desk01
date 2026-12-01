"""Initial check values (spec v3 sections 5.2, 5.4 and 5.6); each is recalibrated from measurements."""

from datetime import timedelta
from typing import Final

# Triggers
T1_LEAN_SECONDS: Final = 8.0  # LEAN_FORWARD sustained before T1 opens
T1_COOLDOWN_SECONDS: Final = 30.0
T4_INITIAL_DELAY_SECONDS: Final = (5.0, 15.0)  # first T4 check after ACTIVE once gate opens
T4_MAX_INTERVAL_SECONDS: Final = 110.0  # cap below the 120 s bracket gap; keeps no minimum gap
T5_MIN_INTERVAL_SECONDS: Final = 60.0  # a student's "Check now"; a guardian's Peek has its own cap
T6_DELAY_SECONDS: Final = (20.0, 30.0)  # confirmation after a first off-task verdict
# A local phone-in-hand hint opens a cloud check at most this often. UNMEASURED: it bounds the
# daily cloud budget (150 checks) while a student keeps a phone in hand; not tuned on any data.
LOCAL_HINT_COOLDOWN_SECONDS: Final = 120.0

# Verdicts
VERDICT_FRESH: Final = timedelta(seconds=120)  # how long a verdict describes the desk
TIER3_CONFIDENCE: Final = 0.8  # below this a tier-3 answer is UNCLEAR
VISION_TIMEOUT_SECONDS: Final = 15.0  # the whole vision-check call, network included: credential fetch plus the cloud call (Lambda timeout 30 s, Gemini call 12 s)

# Enforcement
ENFORCEMENT_GAP_SECONDS: Final = (20.0, 120.0)  # between the two agreeing off-task verdicts
ENFORCEMENT_COOLDOWN_SECONDS: Final = 300.0

# Desk crop (never a full frame; RAM only)
CROP_LONG_SIDE: Final = 640
CROP_JPEG_QUALITY: Final = 75
CROP_RETRY_QUALITY: Final = 60  # once, when the first encoding is over the target
CROP_TARGET_BYTES: Final = 40_000
CROP_MARGIN: Final = 0.10  # of the frame, around the hands
CROP_SHOULDER_MARGIN: Final = 0.03  # of the frame height: the crop starts this far below the shoulder line
CROP_MIN_SIDE: Final = 32  # pixels; a smaller region falls back to the fixed one
# Fixed region when nothing better is known: the whole lower half of the home view.
CROP_FALLBACK_TOP: Final = 0.5
# Without keypoints: the lower part of the person box.
CROP_BOX_LOWER_FRACTION: Final = 0.6
