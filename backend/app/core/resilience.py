from __future__ import annotations

import asyncio
import functools
import time
from typing import Any, Awaitable, Callable, Dict, Optional, TypeVar

import pybreaker
from tenacity import (
    AsyncRetrying,
    RetryError,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
    wait_fixed,
    wait_random,
)

from app.core.config import settings
from app.core.logging_setup import bind_logger, logger
from app.core.metrics import (
    CIRCUIT_BREAKER_STATE,
    UPSTREAM_CALLS_TOTAL,
    UPSTREAM_DURATION,
    UPSTREAM_RETRIES_TOTAL,
)
from app.core.tracing import annotate_span, get_tracer, set_span_outcome

F = TypeVar("F", bound=Callable[..., Any])
AF = TypeVar("AF", bound=Callable[..., Awaitable[Any]])

_circuit_breakers: Dict[str, pybreaker.CircuitBreaker] = {}
_tracer = get_tracer("tantra.resilience")


def _state_code(state: str) -> int:
    return {"closed": 0, "open": 1, "half_open": 2}.get(state, 0)


def _get_state(cb: pybreaker.CircuitBreaker) -> str:
    for attr in ("current_state", "_state", "state"):
        v = getattr(cb, attr, None)
        if isinstance(v, str):
            return v
        if isinstance(v, type):
            continue
        if hasattr(v, "name"):
            return str(v.name).lower()
    return "closed"


def get_circuit_breaker(service: str) -> pybreaker.CircuitBreaker:
    if service in _circuit_breakers:
        return _circuit_breakers[service]

    def _on_state_change(new_state: str) -> None:
        log = bind_logger(upstream_service=service)
        log.info(f"Circuit breaker for {service} transitioned to {new_state}")
        CIRCUIT_BREAKER_STATE.labels(service=service).set(_state_code(new_state))

    try:
        listener_cls = type(
            "Listener",
            (pybreaker.CircuitBreakerListener,),
            {
                "state_change": lambda self_s, old, new: _on_state_change(str(new).lower()),
                "failure": lambda self_s, exc: None,
                "success": lambda self_s: None,
            },
        )
        listeners = [listener_cls()]
    except Exception:
        listeners = []

    try:
        cb = pybreaker.CircuitBreaker(
            fail_max=settings.circuit_breaker.failure_threshold,
            reset_timeout=settings.circuit_breaker.recovery_timeout,
            listeners=listeners,
        )
    except TypeError:
        cb = pybreaker.CircuitBreaker(
            fail_max=settings.circuit_breaker.failure_threshold,
            reset_timeout=settings.circuit_breaker.recovery_timeout,
        )

    _circuit_breakers[service] = cb
    try:
        CIRCUIT_BREAKER_STATE.labels(service=service).set(_state_code(_get_state(cb)))
    except Exception:
        pass
    return cb


class _RetryContext:
    def __init__(self, service: str, method: str):
        self.service = service
        self.method = method


def _build_retry_wait():
    backoff = settings.retry.backoff
    if backoff == "fixed":
        return wait_fixed(settings.retry.wait_min / 1000.0)
    if backoff == "random":
        return wait_random(settings.retry.wait_min / 1000.0, settings.retry.wait_max / 1000.0)
    return wait_exponential(
        min=settings.retry.wait_min / 1000.0,
        max=settings.retry.wait_max / 1000.0,
        multiplier=settings.retry.wait_multiplier,
    )


async def _call_with_cb(cb: pybreaker.CircuitBreaker, fn: Callable[[], Awaitable[Any]]) -> Any:
    try:
        call_async = getattr(cb, "call_async", None)
        if callable(call_async):
            return await call_async(fn)
    except Exception:
        pass
    state = _get_state(cb)
    if state == "open":
        raise pybreaker.CircuitBreakerError("Circuit breaker is open")
    try:
        return await fn()
    except Exception:
        try:
            cb.open()
        except Exception:
            pass
        raise


def resilient_ecosystem_call(
    service: str,
    method: str,
    endpoint: str = "",
    expected_exceptions: Optional[tuple] = None,
    retryable_exceptions: Optional[tuple] = None,
    max_attempts: Optional[int] = None,
    timeout_seconds: Optional[float] = None,
):
    expected = expected_exceptions or (Exception,)
    retryable = retryable_exceptions or (
        TimeoutError,
        ConnectionError,
        OSError,
        asyncio.TimeoutError,
    )
    attempts = max_attempts or settings.retry.max_attempts
    wait = _build_retry_wait()
    cb = get_circuit_breaker(service)

    def decorator(func: AF) -> AF:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            log = bind_logger(
                upstream_service=service,
                upstream_method=method,
                upstream_endpoint=endpoint,
            )
            last_exc: Optional[BaseException] = None
            start = time.perf_counter()
            state_before = _get_state(cb)
            labels = {"service": service, "method": method, "endpoint": endpoint or func.__name__}
            try:
                with _tracer.start_as_current_span(f"ecosystem.{service}.{method}") as span:
                    annotate_span(
                        span,
                        bhiv_tantra_upstream_service=service,
                        bhiv_tantra_upstream_method=method,
                        bhiv_tantra_upstream_endpoint=endpoint,
                        resilience_circuit_state=state_before,
                        resilience_max_attempts=attempts,
                    )
                    attempt = 0
                    last_attempt = False
                    async for _ in AsyncRetrying(
                        reraise=True,
                        stop=stop_after_attempt(attempts),
                        wait=wait,
                        retry=retry_if_exception_type(retryable),
                    ):
                        attempt += 1
                        last_attempt = attempt == attempts
                        if attempt > 1:
                            UPSTREAM_RETRIES_TOTAL.labels(
                                service=service,
                                method=method,
                                reason=type(last_exc).__name__ if last_exc else "retry_policy",
                            ).inc()
                            log.info(f"Upstream retry attempt {attempt}/{attempts}", exc_info=last_exc)
                        cur_state = _get_state(cb)
                        try:
                            CIRCUIT_BREAKER_STATE.labels(service=service).set(_state_code(cur_state))
                        except Exception:
                            pass

                        async def _invoke():
                            coro = func(*args, **kwargs)
                            if timeout_seconds:
                                coro = asyncio.wait_for(coro, timeout=timeout_seconds)
                            return await coro

                        try:
                            result = await _call_with_cb(cb, _invoke)
                            duration = time.perf_counter() - start
                            try:
                                UPSTREAM_CALLS_TOTAL.labels(
                                    status="success",
                                    circuit_state=cur_state,
                                    **labels,
                                ).inc()
                                UPSTREAM_DURATION.labels(service=service, method=method).observe(duration)
                            except Exception:
                                pass
                            set_span_outcome(span, True)
                            return result
                        except pybreaker.CircuitBreakerError as cbe:
                            last_exc = cbe
                            log.warning(f"Circuit breaker open for {service}")
                            try:
                                UPSTREAM_CALLS_TOTAL.labels(
                                    status="circuit_open",
                                    circuit_state=_get_state(cb),
                                    **labels,
                                ).inc()
                            except Exception:
                                pass
                            set_span_outcome(span, False, "circuit_open")
                            if last_attempt:
                                raise
                        except expected as ee:
                            last_exc = ee
                            try:
                                UPSTREAM_CALLS_TOTAL.labels(
                                    status=type(ee).__name__,
                                    circuit_state=cur_state,
                                    **labels,
                                ).inc()
                            except Exception:
                                pass
                            set_span_outcome(span, False, type(ee).__name__)
                            if last_attempt or not isinstance(ee, retryable):
                                raise
                        except Exception as ue:
                            last_exc = ue
                            log.warning(f"Unexpected upstream error from {service}", exc_info=True)
                            try:
                                UPSTREAM_CALLS_TOTAL.labels(
                                    status="unexpected_error",
                                    circuit_state=cur_state,
                                    **labels,
                                ).inc()
                            except Exception:
                                pass
                            set_span_outcome(span, False, type(ue).__name__)
                            raise
                    duration = time.perf_counter() - start
                    try:
                        UPSTREAM_DURATION.labels(service=service, method=method).observe(duration)
                    except Exception:
                        pass
            except RetryError as re:
                last_exc = re.last_attempt.exception() if re.last_attempt else re
                duration = time.perf_counter() - start
                try:
                    UPSTREAM_DURATION.labels(service=service, method=method).observe(duration)
                except Exception:
                    pass
                log.error(f"Upstream {service} {method} failed after {attempts} attempts", exc_info=True)
                if last_exc:
                    raise last_exc
                raise
            except Exception:
                duration = time.perf_counter() - start
                try:
                    UPSTREAM_DURATION.labels(service=service, method=method).observe(duration)
                except Exception:
                    pass
                raise

        return wrapper  # type: ignore[return-value]

    return decorator


def with_timeout(seconds: float):
    def decorator(func: AF) -> AF:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            return await asyncio.wait_for(func(*args, **kwargs), timeout=seconds)

        return wrapper  # type: ignore[return-value]

    return decorator


def circuit_state_for(service: str) -> str:
    cb = get_circuit_breaker(service)
    return _get_state(cb)
