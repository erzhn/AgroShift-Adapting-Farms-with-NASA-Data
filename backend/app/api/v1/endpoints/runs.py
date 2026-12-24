"""Прогоны: деньги, корма, стресс-тест, точки поломки. Реализация — app/services/strategies.py."""

from fastapi import APIRouter, Body, Depends, status

from app.api.deps import require
from app.core.permissions import Obj
from app.schemas.strategies import (
    BreakpointsResponse,
    CashflowResponse,
    FeedResponse,
    RunRequest,
    RunSummary,
    StrategyOut,
    StressRequest,
    StressResponse,
)
from app.services import strategies as service

# Во всех ответах есть деньги хозяйства, поэтому право — FARM_FINANCE, а не STRATEGIES
router = APIRouter(tags=["runs"], dependencies=[Depends(require(Obj.FARM_FINANCE, "R"))])


@router.post(
    "/runs", summary="Прогон стратегии через сценарий", response_model=StrategyOut,
    status_code=status.HTTP_201_CREATED,
)
def create_run(req: RunRequest) -> StrategyOut:
    """Та же схема посевов в других условиях; исходный прогон остаётся прежним."""
    return service.run_scenario(req)


@router.get("/runs/{run_id}/metrics", summary="Метрики P10/P50/P90", response_model=RunSummary)
def get_metrics(run_id: str) -> RunSummary:
    return service.get_run_summary(run_id)


@router.get(
    "/runs/{run_id}/cashflow",
    summary="Денежный поток по месяцам",
    response_model=CashflowResponse,
)
def get_cashflow(run_id: str) -> CashflowResponse:
    """Остаток по месяцам (P10/P50/P90), линия резерва, кассовый разрыв (М9)."""
    return service.get_cashflow(run_id)


@router.get("/runs/{run_id}/feed", summary="Кормовой баланс", response_model=FeedResponse)
def get_feed(run_id: str) -> FeedResponse:
    """Потребность, запас, покупка и продажа корма по месяцам, т сухого вещества (М8)."""
    return service.get_feed(run_id)


@router.post(
    "/runs/{run_id}/stress",
    summary="Стресс-тест по ползункам",
    response_model=StressResponse,
)
def stress_run(run_id: str, req: StressRequest | None = Body(default=None)) -> StressResponse:
    """Исходный план в новых условиях против исправленного, цена адаптации (М12)."""
    return service.stress(run_id, req or StressRequest())


@router.get(
    "/runs/{run_id}/breakpoints",
    summary="Точки поломки",
    response_model=BreakpointsResponse,
)
def get_breakpoints(run_id: str) -> BreakpointsResponse:
    """Минимальное отклонение каждого фактора, ломающее план, + «было в N из 30 лет» (М13)."""
    return service.get_breakpoints(run_id)
