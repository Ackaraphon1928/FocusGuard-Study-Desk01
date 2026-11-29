"""Project-defined suitability curves for the four scored desk conditions."""

from math import isclose

from .models import ScoreResult, ScoreWeights, SensorSnapshot


VERSION = 2
MINIMUM_COVERAGE_PERCENT = 50
# Provisional noise curve for the uncalibrated I2S microphone, in dBFS (0 is
# digital full scale). Full points at or below the quiet level (the quiet_dbfs
# setting), falling linearly to zero over NOISE_FALLOFF_DB. Placeholders until
# the microphone is re-baselined.
NOISE_FALLOFF_DB = 30
POSTURE_POINTS = {"GOOD": 100, "SLOUCH": 35, "LEAN_FORWARD": 35, "LEAN_LEFT_RIGHT": 35}


def _range_points(value: float | None, low: float, high: float, falloff: float) -> float | None:
    if value is None:
        return None
    distance = max(low - value, value - high, 0)
    return 100 * max(0, 1 - distance / falloff)


def calculate(
    sensors: SensorSnapshot,
    weights: ScoreWeights,
    quiet_dbfs: float,
    *,
    present: bool | None = None,
) -> ScoreResult:
    occupied = sensors["occupied"]
    weight = weights.model_dump()
    components: dict[str, float | None] = dict.fromkeys(weight)
    contributions: dict[str, float | None] = dict.fromkeys(weight)
    coverage = 0.0
    total = None
    status = "EMPTY" if occupied == 0 else "UNAVAILABLE"
    should_score = occupied == 1 or (occupied is None and present is True)
    if should_score:
        noise = sensors["noise_dbfs"]
        components = {
            "noise": 100 * max(0, 1 - max(0, noise - quiet_dbfs) / NOISE_FALLOFF_DB) if noise is not None else None,
            "temperature": _range_points(sensors["temperature_c"], 23, 27, 10),
            "humidity": _range_points(sensors["humidity_percent"], 40, 60, 30),
            "posture": POSTURE_POINTS.get(sensors["posture"]),
        }
        observed = {key: value for key, value in components.items() if value is not None and weight[key] > 0}
        observed_weight = sum(weight[key] for key in observed)
        coverage = observed_weight / sum(weight.values()) * 100
        if coverage >= MINIMUM_COVERAGE_PERCENT or isclose(coverage, MINIMUM_COVERAGE_PERCENT):
            points = {key: value * weight[key] / observed_weight for key, value in observed.items()}
            total = round(sum(points.values()), 1)
            contributions.update({key: round(value, 1) for key, value in points.items()})
            status = "GOOD" if total >= 80 else "FAIR" if total >= 60 else "NEEDS ATTENTION"
    return {
        "version": VERSION,
        "total": total,
        "components": {key: round(value, 1) if value is not None else None for key, value in components.items()},
        "weights": weight,
        "contributions": contributions,
        "coverage_percent": round(coverage, 2),
        "minimum_coverage_percent": MINIMUM_COVERAGE_PERCENT,
        "status": status,
    }
