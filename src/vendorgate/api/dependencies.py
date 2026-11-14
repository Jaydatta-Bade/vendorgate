"""FastAPI dependencies shared by the routes."""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request

from vendorgate.api.problems import ProblemError
from vendorgate.api.services import Services
from vendorgate.store import RequestRecord


def get_services(request: Request) -> Services:
    """Services created by the app's lifespan."""
    services: Services = request.app.state.services
    return services


async def existing_request(
    request_id: UUID, services: Annotated[Services, Depends(get_services)]
) -> RequestRecord:
    """Load the request named in the path, or answer 404."""
    record = await services.store.get(request_id)
    if record is None:
        raise ProblemError(404, f"request {request_id} does not exist")
    return record
