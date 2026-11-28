"""Project-defined suitability curves for the four scored desk conditions."""

from math import isclose


VERSION = 2
WEIGHTS = {"noise": .30, "temperature": .20, "humidity": .15, "posture": .35}
MINIMUM_COVERAGE_PERCENT = 50
# Provisional noise curve for the uncalibrated I2S microphone, in dBFS (0 is
# digital full scale). Full points at or below QUIET_DBFS, falling linearly to
# zero over NOISE_FALLOFF_DB. Placeholders until the microphone is re-baselined.
QUIET_DBFS = -50
NOISE_FALLOFF_DB = 30
POSTURE_POINTS = {"GOOD": 100, "SLOUCH": 35, "LEAN_FORWARD": 35, "LEAN_LEFT_RIGHT": 35}


def _range_points(value, low, high, falloff):
    if value is None:
        return None
    distance = max(low - value, value - high, 0)
    return 100 * max(0, 1 - distance / falloff)


def calculate(sensors, weights):
    occupied = sensors["occupied"]
    components = dict.fromkeys(weights)
    contributions = dict.fromkeys(weights)
    coverage = 0.0
    total = None
    status = "EMPTY" if occupied == 0 else "UNAVAILABLE"
    if occupied == 1:
        noise = sensors["noise_dbfs"]
        components = {
            "noise": 100 * max(0, 1 - max(0, noise - QUIET_DBFS) / NOISE_FALLOFF_DB) if noise is not None else None,
            "temperature": _range_points(sensors["temperature_c"], 23, 27, 10),
            "humidity": _range_points(sensors["humidity_percent"], 40, 60, 30),
            "posture": POSTURE_POINTS.get(sensors["posture"]),
        }
        observed = {key: value for key, value in components.items() if value is not None and weights[key] > 0}
        observed_weight = sum(weights[key] for key in observed)
        coverage = observed_weight / sum(weights.values()) * 100
        if coverage >= MINIMUM_COVERAGE_PERCENT or isclose(coverage, MINIMUM_COVERAGE_PERCENT):
            points = {key: value * weights[key] / observed_weight for key, value in observed.items()}
            total = round(sum(points.values()), 1)
            contributions.update({key: round(value, 1) for key, value in points.items()})
            status = "GOOD" if total >= 80 else "FAIR" if total >= 60 else "NEEDS ATTENTION"
    return {
        "version": VERSION,
        "total": total,
        "components": {key: round(value, 1) if value is not None else None for key, value in components.items()},
        "weights": dict(weights),
        "contributions": contributions,
        "coverage_percent": round(coverage, 2),
        "minimum_coverage_percent": MINIMUM_COVERAGE_PERCENT,
        "status": status,
    }
