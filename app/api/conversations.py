from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response

from app.schemas.conversations import (
    ConversationListResponse,
    ConversationListItem,
    ConversationPagination,
    ConversationTitleUpdate,
    ConversationDetailItem
)
from app.services.conversations import ConversationService

if TYPE_CHECKING:
    from app.core.runtime import Runtime


router = APIRouter(prefix='/api/v1/conversations', tags=['conversations'])


def service(request: Request) -> ConversationService:
    runtime: Runtime = request.app.state.get_runtime()
    if runtime.conversations is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE)
    return runtime.conversations


def current_token(request: Request, response: Response) -> str:
    response.headers['Cache-Control'] = 'no-store'
    runtime: Runtime = request.app.state.get_runtime()
    if runtime.sessions is not None:
        token = runtime.sessions.get_active_token(request.cookies)
        if token is not None:
            return token
    raise _invalid_session()


def _invalid_session() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail='유효한 채팅 세션이 없습니다.',
        headers={'Cache-Control': 'no-store'},
    )


CurrentToken = Annotated[str, Depends(current_token)]
Conversations = Annotated[ConversationService, Depends(service)]


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail='대화를 찾을 수 없습니다.',
        headers={'Cache-Control': 'no-store'},
    )


@router.post('', status_code=status.HTTP_201_CREATED)
def create_conversation(token: CurrentToken, conversations: Conversations) -> ConversationListItem:
    conversation = conversations.create(token)
    if conversation is None:
        raise _invalid_session()
    return conversation


@router.get('')
def list_conversations(
    token: CurrentToken,
    conversations: Conversations,
    pagination: Annotated[ConversationPagination, Query()],
) -> ConversationListResponse:
    return conversations.list(token, limit=pagination.limit, offset=pagination.offset)


@router.get('/{id}')
def get_conversation(id: str, token: CurrentToken, conversations: Conversations) -> ConversationDetailItem:
    conversation = conversations.get(token, id)
    if conversation is None:
        raise _not_found()
    return conversation


@router.patch('/{id}')
def update_conversation_title(
    id: str, body: ConversationTitleUpdate, token: CurrentToken, conversations: Conversations
) -> ConversationListItem:
    conversation = conversations.update_title(token, id, body.title)
    if conversation is None:
        raise _not_found()
    return conversation


@router.delete('/{id}', status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(id: str, token: CurrentToken, conversations: Conversations) -> None:
    if not conversations.soft_delete(token, id):
        raise _not_found()


@router.post('/{id}/close', status_code=status.HTTP_204_NO_CONTENT)
def close_conversation(id: str, token: CurrentToken, conversations: Conversations) -> None:
    if not conversations.close(token, id):
        raise _not_found()
