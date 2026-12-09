from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import Response

from app.schemas.sessions import SessionStatusResponse
from app.services.sessions import SESSION_COOKIE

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


@router.get('/current')
def get_session_status(request: Request, response: Response) -> SessionStatusResponse:
    token = request.cookies.get(SESSION_COOKIE)
    if token is None or not service(request).is_active(token):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail='유효한 채팅 세션이 없습니다.',
            headers={'Cache-Control': 'no-store'},
        )
    response.headers['Cache-Control'] = 'no-store'
    return SessionStatusResponse(valid=True)


@router.delete('/current', status_code=status.HTTP_204_NO_CONTENT)
def revoke_session(request: Request) -> Response:
    token = request.cookies.get(SESSION_COOKIE)
    if token is not None:
        service(request).revoke(token)

    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(
        SESSION_COOKIE,
        httponly=True,
        secure=request.url.scheme == 'https',
        samesite='lax',
    )
    response.headers['Cache-Control'] = 'no-store'
    return response
