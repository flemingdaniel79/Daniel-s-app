"""Shared fixtures for the generated API tests."""

from collections.abc import Collection, Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from api.routers.api.internal.health import draining
from env.telemetry import env as telemetry_env
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mistralai_capabilities.fastapi.hooks import FastAPIHooks
from mistralai_capabilities.fastapi.routing import create_api_router
from opentelemetry.metrics import set_meter_provider
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

telemetry_env.telemetry_enabled = False


def build_app(
    *,
    hooks: FastAPIHooks | None = None,
    routers: str = "api.routers",
    prefix: str = "",
    serves: Collection[str] = (),
) -> FastAPI:
    """The app with ``hooks``; ``serves`` mounts only the route subtrees a test calls (see ``create_api_router``)."""
    # Importing api.main constructs its module-level app, so do it only after telemetry is disabled.
    from api.main import create_app

    app = create_app(
        hooks=hooks if hooks is not None else FastAPIHooks.empty(),
        router=create_api_router(routers, prefix=prefix, serves=serves),
    )
    app.dependency_overrides[draining] = lambda: False
    return app


@pytest.fixture
def client() -> TestClient:
    return TestClient(build_app())


class _MetricReader:
    def __init__(self, reader: InMemoryMetricReader) -> None:
        self._reader = reader
        self._baseline = self._snapshot()

    def _snapshot(
        self,
    ) -> dict[
        tuple[str, tuple[tuple[str, str], ...]],
        tuple[dict[str, Any], float, float | None],
    ]:
        snapshot = {}
        metrics_data = self._reader.get_metrics_data()
        if metrics_data is None:
            return snapshot
        for resource_metric in metrics_data.resource_metrics:
            for scope_metric in resource_metric.scope_metrics:
                for metric in scope_metric.metrics:
                    for point in metric.data.data_points:
                        attributes = dict(point.attributes or {})
                        key = (
                            metric.name,
                            tuple(
                                sorted(
                                    (name, repr(value))
                                    for name, value in attributes.items()
                                )
                            ),
                        )
                        if hasattr(point, "count"):
                            snapshot[key] = (
                                attributes,
                                float(point.sum),
                                float(point.count),
                            )
                        else:
                            snapshot[key] = (attributes, float(point.value), None)
        return snapshot

    def points(self, name: str, attributes: dict[str, Any] | None = None) -> list[Any]:
        points = []
        for key, (current_attributes, value, count) in self._snapshot().items():
            metric_name, _ = key
            if metric_name != name or not all(
                current_attributes.get(key) == value
                for key, value in (attributes or {}).items()
            ):
                continue
            _, baseline_value, baseline_count = self._baseline.get(key, ({}, 0.0, None))
            points.append(
                SimpleNamespace(
                    attributes=current_attributes,
                    value=value - baseline_value,
                    count=None if count is None else count - (baseline_count or 0.0),
                )
            )
        return points

    def total(self, name: str, attributes: dict[str, Any] | None = None) -> float:
        return sum(
            point.count if point.count is not None else point.value
            for point in self.points(name, attributes)
        )


@pytest.fixture(scope="session", autouse=True)
def meter_provider() -> Iterator[InMemoryMetricReader]:
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    set_meter_provider(provider)
    yield reader
    provider.shutdown()


@pytest.fixture
def metric_reader(meter_provider: InMemoryMetricReader) -> _MetricReader:
    return _MetricReader(meter_provider)
