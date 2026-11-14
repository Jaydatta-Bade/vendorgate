"""Long-lived objects the routes use, created once per app start."""

from dataclasses import dataclass

from vendorgate.common.config import Settings
from vendorgate.orchestrator.graph import ReviewGraph
from vendorgate.orchestrator.worker import ReviewWorker
from vendorgate.store import Pool, ReviewStore


@dataclass(frozen=True, slots=True)
class Services:
    """Everything a route needs; held on `app.state.services`."""

    settings: Settings
    pool: Pool
    store: ReviewStore
    graph: ReviewGraph
    worker: ReviewWorker
