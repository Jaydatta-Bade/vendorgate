"""Retention: delete stored document text once a request is past its retention period.

Contract and security-summary text lives only in the review's checkpoints,
so deleting the thread removes it. The request, decision and audit rows
stay; they hold no document text.
"""

from datetime import datetime, timedelta

from langgraph.checkpoint.base import BaseCheckpointSaver

from vendorgate.common.logging import get_logger
from vendorgate.domain.base import utc_now
from vendorgate.store import ReviewStore

log = get_logger(__name__)


async def purge_expired_documents(
    store: ReviewStore,
    checkpointer: BaseCheckpointSaver[str],
    *,
    retention_days: int,
    now: datetime | None = None,
) -> int:
    """Delete the checkpoints of requests finished more than `retention_days` ago.

    Safe to rerun: a purged request is marked and skipped next time, and a
    run interrupted between the two steps just deletes nothing on retry.

    Returns:
        How many requests were purged.
    """
    cutoff = (now or utc_now()) - timedelta(days=retention_days)
    request_ids = await store.list_purgeable(cutoff)
    for request_id in request_ids:
        await checkpointer.adelete_thread(str(request_id))
        await store.mark_purged(request_id)
    log.info("documents_purged", count=len(request_ids), cutoff=cutoff.isoformat())
    return len(request_ids)
