"""FastAPI application factory with OpenTelemetry ODD instrumentation."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from opentelemetry.trace import SpanKind, Status, StatusCode

from app.api.routes import health_router, v1_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, set_correlation_id
from app.observability.metrics import record_http_request
from app.observability.telemetry import (
    configure_observability,
    extract_trace_context,
    get_active_trace_ids,
    get_tracer,
    sanitize_span_attributes,
)


def _normalized_route(request: Request) -> str:
    """Return low-cardinality FastAPI route template (never raw UUID path segments)."""
    route = request.scope.get("route")
    path_template = getattr(route, "path", None)
    if isinstance(path_template, str) and path_template:
        return path_template
    return "unmatched"


def create_app(*, configure_otel: bool = True) -> FastAPI:
    """Instantiate and configure the BankOps AI FastAPI application."""
    settings = get_settings()
    configure_logging()
    if configure_otel:
        configure_observability(
            service_name=settings.otel_service_name,
            environment=settings.app_env,
            otlp_endpoint=settings.otel_exporter_otlp_endpoint,
        )

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description=settings.simulator_disclaimer,
    )

    @app.middleware("http")
    async def observability_and_correlation_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        correlation_id = request.headers.get("X-Correlation-ID") or str(uuid4())
        set_correlation_id(correlation_id)

        parent_ctx = extract_trace_context(request.headers)
        tracer = get_tracer("bankops.http")
        start = time.perf_counter()

        with tracer.start_as_current_span(
            f"HTTP {request.method}",
            context=parent_ctx,
            kind=SpanKind.SERVER,
        ) as span:
            response = await call_next(request)
            duration = time.perf_counter() - start
            route = _normalized_route(request)
            span.update_name(f"HTTP {request.method} {route}")
            span.set_attributes(
                sanitize_span_attributes(
                    {
                        "http.request.method": request.method,
                        "http.route": route,
                        "http.response.status_code": response.status_code,
                    }
                )
            )
            if response.status_code >= 500:
                span.set_status(Status(StatusCode.ERROR))

            record_http_request(
                method=request.method,
                route=route,
                status_code=response.status_code,
                duration_seconds=duration,
            )

            trace_id, _ = get_active_trace_ids()
            response.headers["X-Correlation-ID"] = correlation_id
            response.headers["X-Trace-ID"] = trace_id
            response.headers["X-BankOps-Simulator"] = "educational-only"
            return response

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(v1_router)
    return app


app = create_app()
