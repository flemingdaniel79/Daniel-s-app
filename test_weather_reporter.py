import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from weather_reporter import (
    CURRENT_FIELDS,
    WeatherError,
    create_weather_report,
    fetch_json,
    main,
)

GEOCODING_PAYLOAD = {
    "results": [
        {
            "id": 5128581,
            "name": "New York",
            "latitude": 40.71427,
            "longitude": -74.00597,
            "country_code": "US",
            "admin1": "New York",
            "country": "United States",
            "timezone": "America/New_York",
        }
    ]
}
FORECAST_PAYLOAD = {
    "latitude": 40.71427,
    "longitude": -74.00597,
    "timezone": "America/New_York",
    "current_units": {
        "time": "iso8601",
        "interval": "seconds",
        "temperature_2m": "°C",
        "relative_humidity_2m": "%",
        "apparent_temperature": "°C",
        "weather_code": "wmo code",
        "wind_speed_10m": "km/h",
    },
    "current": {
        "time": "2026-01-15T12:00",
        "interval": 900,
        "temperature_2m": 21.5,
        "relative_humidity_2m": 60,
        "apparent_temperature": 22.0,
        "weather_code": 2,
        "wind_speed_10m": 12.4,
    },
}


class FakeFetcher:
    def __init__(self, geocoding: dict, forecast: dict) -> None:
        self.geocoding = geocoding
        self.forecast = forecast
        self.urls: list[str] = []

    def __call__(self, url: str) -> dict:
        self.urls.append(url)
        if url.startswith("https://geocoding-api.open-meteo.com/"):
            return deepcopy(self.geocoding)
        if url.startswith("https://api.open-meteo.com/"):
            return deepcopy(self.forecast)
        raise AssertionError(f"Unexpected URL: {url}")


class FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self) -> bytes:
        return self.payload


class WeatherReporterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.geocoding = deepcopy(GEOCODING_PAYLOAD)
        self.forecast = deepcopy(FORECAST_PAYLOAD)

    def make_fetcher(self) -> FakeFetcher:
        return FakeFetcher(self.geocoding, self.forecast)

    def test_create_report_combines_location_and_current_weather(self) -> None:
        fetcher = self.make_fetcher()

        report = create_weather_report(" New York ", fetcher)

        self.assertEqual(report.source, "Open-Meteo")
        self.assertEqual(report.location.name, "New York")
        self.assertEqual(report.location.country, "United States")
        self.assertEqual(report.current.conditions, "Partly cloudy")
        self.assertEqual(report.current.temperature_celsius, 21.5)
        self.assertEqual(len(fetcher.urls), 2)

        geocoding_query = parse_qs(urlsplit(fetcher.urls[0]).query)
        forecast_query = parse_qs(urlsplit(fetcher.urls[1]).query)
        self.assertEqual(geocoding_query["name"], ["New York"])
        self.assertEqual(geocoding_query["count"], ["1"])
        self.assertEqual(forecast_query["latitude"], ["40.71427"])
        self.assertEqual(forecast_query["longitude"], ["-74.00597"])
        self.assertEqual(forecast_query["timezone"], ["auto"])
        self.assertEqual(forecast_query["current"][0].split(","), list(CURRENT_FIELDS))

    def test_empty_city_is_rejected_without_fetching(self) -> None:
        fetcher = self.make_fetcher()

        with self.assertRaisesRegex(WeatherError, "City name cannot be empty"):
            create_weather_report("   ", fetcher)

        self.assertEqual(fetcher.urls, [])

    def test_unknown_city_is_rejected(self) -> None:
        self.geocoding["results"] = []

        with self.assertRaisesRegex(WeatherError, "No location found"):
            create_weather_report("Nowhere", self.make_fetcher())

    def test_missing_geocoding_results_are_rejected(self) -> None:
        self.geocoding = {}

        with self.assertRaisesRegex(WeatherError, "missing 'results'"):
            create_weather_report("New York", self.make_fetcher())

    def test_invalid_coordinates_are_rejected(self) -> None:
        self.geocoding["results"][0]["latitude"] = 120

        with self.assertRaisesRegex(WeatherError, "latitude"):
            create_weather_report("New York", self.make_fetcher())

    def test_optional_location_fields_default_to_none(self) -> None:
        del self.geocoding["results"][0]["country"]
        del self.geocoding["results"][0]["admin1"]

        report = create_weather_report("New York", self.make_fetcher())

        self.assertIsNone(report.location.country)
        self.assertIsNone(report.location.region)

    def test_missing_current_field_is_rejected(self) -> None:
        del self.forecast["current"]["temperature_2m"]

        with self.assertRaisesRegex(WeatherError, "temperature_2m"):
            create_weather_report("New York", self.make_fetcher())

    def test_out_of_range_humidity_is_rejected(self) -> None:
        self.forecast["current"]["relative_humidity_2m"] = 120

        with self.assertRaisesRegex(WeatherError, "at most 100"):
            create_weather_report("New York", self.make_fetcher())

    def test_unexpected_units_are_rejected(self) -> None:
        self.forecast["current_units"]["temperature_2m"] = "°F"

        with self.assertRaisesRegex(WeatherError, "Unexpected unit"):
            create_weather_report("New York", self.make_fetcher())

    def test_unsupported_weather_code_is_rejected(self) -> None:
        self.forecast["current"]["weather_code"] = 4

        with self.assertRaisesRegex(WeatherError, "Unsupported weather code"):
            create_weather_report("New York", self.make_fetcher())

    def test_fetch_json_rejects_malformed_json(self) -> None:
        with patch("weather_reporter.urlopen", return_value=FakeResponse(b"not json")):
            with self.assertRaisesRegex(WeatherError, "not valid UTF-8 JSON"):
                fetch_json("https://example.test/weather")

    def test_fetch_json_wraps_http_errors(self) -> None:
        error = HTTPError(
            "https://example.test/weather",
            503,
            "Unavailable",
            hdrs=None,
            fp=None,
        )
        with patch("weather_reporter.urlopen", side_effect=error):
            with self.assertRaisesRegex(WeatherError, "HTTP 503"):
                fetch_json("https://example.test/weather")

    def test_cli_writes_json_report_and_prints_summary(self) -> None:
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        output = Path(temporary_directory.name) / "reports" / "weather.json"
        stdout = io.StringIO()

        with redirect_stdout(stdout):
            exit_code = main(
                ["New York", "--output", str(output)],
                fetcher=self.make_fetcher(),
            )

        self.assertEqual(exit_code, 0)
        data = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(data["source"], "Open-Meteo")
        self.assertEqual(data["location"]["name"], "New York")
        self.assertEqual(data["current"]["conditions"], "Partly cloudy")
        self.assertIn("Weather for New York", stdout.getvalue())
        self.assertIn("Temperature: 21.5 °C", stdout.getvalue())
        self.assertIn("Report saved to:", stdout.getvalue())

    def test_cli_error_does_not_write_a_report(self) -> None:
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        output = Path(temporary_directory.name) / "weather.json"
        self.geocoding["results"] = []
        stderr = io.StringIO()

        with redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as raised:
                main(
                    ["Nowhere", "--output", str(output)],
                    fetcher=self.make_fetcher(),
                )

        self.assertEqual(raised.exception.code, 1)
        self.assertFalse(output.exists())
        self.assertIn("No location found", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
