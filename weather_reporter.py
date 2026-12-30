from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

GEOCODING_ENDPOINT = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_ENDPOINT = "https://api.open-meteo.com/v1/forecast"
CURRENT_FIELDS = (
    "temperature_2m",
    "relative_humidity_2m",
    "apparent_temperature",
    "weather_code",
    "wind_speed_10m",
)
EXPECTED_UNITS = {
    "temperature_2m": "°C",
    "relative_humidity_2m": "%",
    "apparent_temperature": "°C",
    "wind_speed_10m": "km/h",
}
WEATHER_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snowfall",
    73: "Moderate snowfall",
    75: "Heavy snowfall",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}

Fetcher = Callable[[str], dict[str, Any]]


class WeatherError(Exception):
    pass


@dataclass(frozen=True)
class Location:
    name: str
    latitude: float
    longitude: float
    country: str | None
    region: str | None


@dataclass(frozen=True)
class CurrentWeather:
    observation_time: str
    timezone: str
    temperature_celsius: float
    apparent_temperature_celsius: float
    relative_humidity_percent: float
    weather_code: int
    conditions: str
    wind_speed_kmh: float


@dataclass(frozen=True)
class WeatherReport:
    source: str
    location: Location
    current: CurrentWeather

    def to_dict(self) -> dict[str, object]:
        return {
            "source": self.source,
            "location": asdict(self.location),
            "current": asdict(self.current),
        }


def require_mapping(value: object, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise WeatherError(f"Expected '{field}' to be a JSON object.")
    return value


def require_text(data: dict[str, Any], field: str) -> str:
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        raise WeatherError(f"Expected '{field}' to be a non-empty string.")
    return value


def optional_text(data: dict[str, Any], field: str) -> str | None:
    value = data.get(field)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise WeatherError(f"Expected '{field}' to be a string when provided.")
    return value


def require_number(
    data: dict[str, Any],
    field: str,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    value = data.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WeatherError(f"Expected '{field}' to be a number.")
    number = float(value)
    if not math.isfinite(number):
        raise WeatherError(f"Expected '{field}' to be finite.")
    if minimum is not None and number < minimum:
        raise WeatherError(f"Expected '{field}' to be at least {minimum}.")
    if maximum is not None and number > maximum:
        raise WeatherError(f"Expected '{field}' to be at most {maximum}.")
    return number


def require_integer(
    data: dict[str, Any],
    field: str,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    value = data.get(field)
    if isinstance(value, bool) or not isinstance(value, int):
        raise WeatherError(f"Expected '{field}' to be an integer.")
    if minimum is not None and value < minimum:
        raise WeatherError(f"Expected '{field}' to be at least {minimum}.")
    if maximum is not None and value > maximum:
        raise WeatherError(f"Expected '{field}' to be at most {maximum}.")
    return value


def fetch_json(url: str, timeout: float = 10.0) -> dict[str, Any]:
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "Daniel-s-app-Weather-Reporter/1.0",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = response.read()
    except HTTPError as error:
        raise WeatherError(f"API returned HTTP {error.code}.") from error
    except URLError as error:
        raise WeatherError(f"Could not reach the API: {error.reason}") from error
    except TimeoutError as error:
        raise WeatherError("The API request timed out.") from error

    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise WeatherError("API response was not valid UTF-8 JSON.") from error
    return require_mapping(data, "response")


def build_geocoding_url(city: str) -> str:
    query = urlencode(
        {
            "name": city.strip(),
            "count": 1,
            "language": "en",
            "format": "json",
        }
    )
    return f"{GEOCODING_ENDPOINT}?{query}"


def build_forecast_url(location: Location) -> str:
    query = urlencode(
        {
            "latitude": location.latitude,
            "longitude": location.longitude,
            "current": ",".join(CURRENT_FIELDS),
            "timezone": "auto",
        }
    )
    return f"{FORECAST_ENDPOINT}?{query}"


def parse_location(payload: dict[str, Any]) -> Location:
    if "results" not in payload:
        raise WeatherError("Geocoding response is missing 'results'.")
    results = payload["results"]
    if not isinstance(results, list):
        raise WeatherError("Expected 'results' to be a list.")
    if not results:
        raise WeatherError("No location found for that city.")

    data = require_mapping(results[0], "results[0]")
    return Location(
        name=require_text(data, "name"),
        latitude=require_number(data, "latitude", -90, 90),
        longitude=require_number(data, "longitude", -180, 180),
        country=optional_text(data, "country"),
        region=optional_text(data, "admin1"),
    )


def parse_current_weather(payload: dict[str, Any]) -> CurrentWeather:
    units = require_mapping(payload.get("current_units"), "current_units")
    for field, expected in EXPECTED_UNITS.items():
        actual = require_text(units, field)
        if actual != expected:
            raise WeatherError(
                f"Unexpected unit for '{field}': expected '{expected}', got '{actual}'."
            )

    current = require_mapping(payload.get("current"), "current")
    weather_code = require_integer(current, "weather_code", 0, 99)
    if weather_code not in WEATHER_CODES:
        raise WeatherError(f"Unsupported weather code: {weather_code}.")

    return CurrentWeather(
        observation_time=require_text(current, "time"),
        timezone=require_text(payload, "timezone"),
        temperature_celsius=require_number(current, "temperature_2m"),
        apparent_temperature_celsius=require_number(current, "apparent_temperature"),
        relative_humidity_percent=require_number(
            current,
            "relative_humidity_2m",
            0,
            100,
        ),
        weather_code=weather_code,
        conditions=WEATHER_CODES[weather_code],
        wind_speed_kmh=require_number(current, "wind_speed_10m", 0),
    )


def create_weather_report(city: str, fetcher: Fetcher = fetch_json) -> WeatherReport:
    city = city.strip()
    if not city:
        raise WeatherError("City name cannot be empty.")

    try:
        geocoding_payload = fetcher(build_geocoding_url(city))
        location = parse_location(geocoding_payload)
    except WeatherError as error:
        raise WeatherError(f"Geocoding failed: {error}") from error

    try:
        forecast_payload = fetcher(build_forecast_url(location))
        current = parse_current_weather(forecast_payload)
    except WeatherError as error:
        raise WeatherError(f"Forecast failed: {error}") from error

    return WeatherReport(
        source="Open-Meteo",
        location=location,
        current=current,
    )


def write_report(report: WeatherReport, destination: Path) -> None:
    destination = destination.expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def print_summary(report: WeatherReport) -> None:
    location_parts = [report.location.name]
    if report.location.region and report.location.region != report.location.name:
        location_parts.append(report.location.region)
    if report.location.country:
        location_parts.append(report.location.country)

    current = report.current
    print(f"Weather for {', '.join(location_parts)}")
    print(f"Observed at: {current.observation_time} ({current.timezone})")
    print(f"Conditions: {current.conditions} (code {current.weather_code})")
    print(
        f"Temperature: {current.temperature_celsius:.1f} °C "
        f"(feels like {current.apparent_temperature_celsius:.1f} °C)"
    )
    print(f"Humidity: {current.relative_humidity_percent:.0f}%")
    print(f"Wind speed: {current.wind_speed_kmh:.1f} km/h")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fetch current weather from Open-Meteo and save a validated JSON report."
    )
    parser.add_argument("city", help="City name, quoted when it contains spaces")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("weather_report.json"),
        help="JSON report path (default: weather_report.json)",
    )
    return parser


def main(argv: Sequence[str] | None = None, fetcher: Fetcher = fetch_json) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        report = create_weather_report(args.city, fetcher)
        write_report(report, args.output)
    except (WeatherError, OSError) as error:
        parser.exit(1, f"error: {error}\n")

    print_summary(report)
    print(f"Report saved to: {args.output.expanduser().resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
