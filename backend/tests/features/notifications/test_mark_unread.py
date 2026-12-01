"""A recipient can put a notification back to unread; nobody else can."""

import uuid

import httpx
import pytest

from app.features.notifications.models import NotificationType
from app.features.notifications.service import NotificationService
from app.infrastructure.database import get_db
from app.infrastructure.security.dependencies import get_current_user
from app.main import app
from tests.conftest import as_auth


@pytest.fixture
async def note(session, client):
    service = NotificationService(session)
    created = await service.create(
        user_id=client.id,
        type=NotificationType.ACCOUNT_ROLE_CHANGED,
        title="Role changed",
        body="Your role is now lawyer",
    )
    await service.mark_read(client.id, created.id)
    return created


async def call(session, user, method: str, path: str) -> httpx.Response:
    async def same_session():
        yield session

    app.dependency_overrides[get_db] = same_session
    if user is not None:
        app.dependency_overrides[get_current_user] = lambda: as_auth(user)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        ) as http:
            return await http.request(method, path)
    finally:
        app.dependency_overrides.clear()


async def patch(session, user, path: str) -> httpx.Response:
    return await call(session, user, "PATCH", path)


async def read_state(session, user) -> tuple[int, list[bool], int]:
    """What the recipient's own list and count routes now say: the unread
    count, each notification's read flag, and how many list as unread."""
    count = (await call(session, user, "GET", "/notifications/unread-count")).json()
    listed = (await call(session, user, "GET", "/notifications/")).json()
    unread = (await call(session, user, "GET", "/notifications/?unread_only=true")).json()
    return (
        count["unread"],
        [n["is_read"] for n in listed["notifications"]],
        len(unread["notifications"]),
    )


async def test_the_recipient_marks_a_read_notification_unread(session, client, note):
    assert await read_state(session, client) == (0, [True], 0)

    r = await patch(session, client, f"/notifications/{note.id}/unread")

    assert (r.status_code, r.content) == (204, b"")
    assert await read_state(session, client) == (1, [False], 1)


async def test_marking_it_unread_again_changes_nothing(session, client, note):
    await patch(session, client, f"/notifications/{note.id}/unread")

    r = await patch(session, client, f"/notifications/{note.id}/unread")

    assert r.status_code == 204
    assert await read_state(session, client) == (1, [False], 1)


async def test_another_user_cannot_mark_it_unread(session, client, lawyer, note):
    r = await patch(session, lawyer, f"/notifications/{note.id}/unread")

    assert r.status_code == 404
    assert "Role changed" not in r.text
    assert await read_state(session, client) == (0, [True], 0)


async def test_an_unknown_id_is_not_found(session, client):
    r = await patch(session, client, f"/notifications/{uuid.uuid4()}/unread")

    assert r.status_code == 404


async def test_a_signed_out_caller_is_refused(session, client, note):
    r = await patch(session, None, f"/notifications/{note.id}/unread")

    assert r.status_code == 401
    assert await read_state(session, client) == (0, [True], 0)


def test_the_operation_is_documented():
    op = app.openapi()["paths"]["/notifications/{notification_id}/unread"]["patch"]

    assert {"204", "401", "404"} <= set(op["responses"])
