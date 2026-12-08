from typing import TYPE_CHECKING

from fastapi import APIRouter, Request, status
from fastapi.responses import Response

if TYPE_CHECKING:
    from app.core.runtime import Runtime
    from app.services.sessions import SessionService


router = APIRouter(prefix='/api/v1/sessions', tags=['sessions'])


def service(request: Request) -> 'SessionService':
    runtime: Runtime = request.app.state.get_runtime()
    return runtime.sessions


@router.post('', status_code=status.HTTP_201_CREATED)
def create_session(request: Request, response: Response) -> None:
    service(request).create(response, secure=request.url.scheme == 'https')