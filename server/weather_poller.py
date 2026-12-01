"""Live Open-Meteo rainfall poller for sensor-free real-time flood alerts."""

import json
import logging
import time
import urllib.request
from threading import Event, Thread

import config

log = logging.getLogger("BayanAlert.Weather")
API_TEMPLATE = (
    "https://api.open-meteo.com/v1/forecast"
    "?latitude={lat}&longitude={lon}&current=rain,precipitation&timezone=auto"
)


def map_rain_to_level(rain_mm):
    """Map hourly rainfall (mm/h) to the BayanAlert water-level threshold scale."""
    if rain_mm >= 15.0:
        return 1.85
    if rain_mm >= 7.5:
        return 1.20
    if rain_mm >= 2.5:
        return 0.65
    return 0.25


def fetch_rainfall_mm(lat=None, lon=None, timeout=10):
    """Fetch current rainfall/precipitation (mm/h) from Open-Meteo."""
    url = API_TEMPLATE.format(
        lat=config.OPEN_METEO_LAT if lat is None else lat,
        lon=config.OPEN_METEO_LON if lon is None else lon,
    )
    request = urllib.request.Request(url, headers={"User-Agent": "BayanAlert/2.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    current = payload.get("current") or {}
    rain = float(current.get("rain") or 0.0)
    precipitation = float(current.get("precipitation") or 0.0)
    return max(rain, precipitation)


class WeatherPoller:
    """Background daemon that polls Open-Meteo and feeds readings into AlertEngine."""

    def __init__(self, engine, interval_secs=None):
        self.engine = engine
        self.interval_secs = (
            config.OPEN_METEO_INTERVAL_SECS if interval_secs is None else interval_secs
        )
        self._stop = Event()
        self._seq = 0
        self.thread = Thread(target=self._run, name="open-meteo-poller", daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self._stop.set()
        if self.thread.is_alive():
            self.thread.join(timeout=2)

    def poll_once(self):
        rain_mm = fetch_rainfall_mm()
        level = map_rain_to_level(rain_mm)
        self._seq += 1
        self.engine.reading(
            {"level": level, "node_id": config.OPEN_METEO_NODE_ID, "seq": self._seq},
            "open_meteo",
            time.time_ns(),
        )
        log.info("Open-Meteo rain=%.2f mm/h -> mapped level=%.2f m", rain_mm, level)
        return level

    def _run(self):
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception as error:
                log.warning("Open-Meteo poll failed: %s", error)
            self._stop.wait(self.interval_secs)
