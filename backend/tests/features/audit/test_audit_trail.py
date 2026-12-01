"""The system-wide audit trail: what gets recorded, who may read it, and that
nobody through the app can change it."""

import httpx
import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError

from app.features.admin.service import AdminService
from app.features.audit import AuditTrail, Notice
from app.features.audit.constants import (
    MODULE_DOCUMENTS,
    MODULE_INTEGRITY,
    OUTCOME_FAILURE,
    VISIBILITY_LAWYERS,
)
from app.features.audit.models import AuditEvent
from app.features.audit.repository import AuditFilters
from app.features.audit.service import AuditQueryService
from app.features.documents.workflow.ecopy import DocumentEcopy
from app.features.notifications.models import Notification, NotificationType
from app.infrastructure.database import get_db
from app.infrastructure.security.dependencies import get_current_user
from app.main import app
from app.shared.errors.exceptions import BadRequestError
from tests.conftest import _make_user, as_auth, mark_processed, real_pdf
from tests.features.documents.test_drafting import add_party


async def visible(session, user, **filters) -> list:
    page = await AuditQueryService(session).list(
        as_auth(user), AuditFilters(**filters), limit=100
    )
    return page.events


def actions(events) -> list[str]:
    return [e.action for e in events]


async def notifications(session, user, type) -> list[Notification]:
    result = await session.execute(
        select(Notification).where(
            Notification.user_id == user.id, Notification.type == type
        )
    )
    return list(result.scalars().all())


class NoEmail:
    async def send(self, message) -> bool:
        return True


class FailingEmail:
    async def send(self, message) -> bool:
        return False


@pytest.fixture
async def finalized(session, intake, finalization, storage, lawyer, client, open_book):
    """A finalized deed with `client` on it."""
    me = as_auth(lawyer)
    doc = await intake.upload_signed(me, real_pdf("deed"), "Deed of Sale", open_book.id)
    await mark_processed(session, doc.document_id)
    await finalization.finalize(me, doc.document_id)
    await add_party(session, doc.document_id, client)
    return doc.document_id


# === Recording ===


async def test_every_lifecycle_action_is_recorded_with_its_actor(
    session, intake, lawyer
):
    doc = await intake.open_document(as_auth(lawyer), "Deed of Sale")

    [event] = await visible(session, lawyer)

    assert event.action == "document.open"
    assert event.module == MODULE_DOCUMENTS
    assert event.document_id == doc.document_id
    assert (event.resource_type, event.resource_id) == ("document", str(doc.document_id))
    assert (event.actor.type, event.actor.id, event.actor.role) == (
        "user",
        lawyer.id,
        "lawyer",
    )
    assert event.actor.name == "Lawyer Test"
    assert event.outcome == "success"
    assert "Deed of Sale" in event.description
    assert event.details == {"from_stage": None, "to_stage": "PREPARING"}


async def test_a_finalized_document_has_its_whole_history(session, finalized, lawyer):
    assert actions(await visible(session, lawyer, module=MODULE_DOCUMENTS)) == [
        "document.finalize",
        "document.upload_signed",
    ]


async def test_ecopy_decisions_are_recorded_for_the_client_and_the_owner(
    session, storage, finalized, lawyer, client
):
    ecopy = DocumentEcopy(session, NoEmail())
    request = await ecopy.request(as_auth(client), finalized)
    await ecopy.approve(as_auth(lawyer), finalized, request.id)

    ecopy_actions = [
        "ecopy.delivered",
        "ecopy.delivery_attempted",
        "ecopy.approved",
        "ecopy.requested",
    ]
    assert actions(await visible(session, client, module="ecopy")) == ecopy_actions
    assert actions(await visible(session, lawyer, module="ecopy")) == ecopy_actions

    [delivered] = await visible(session, lawyer, action="ecopy.delivered")
    # The recipient's address is in the e-copy history, never here.
    assert client.email not in str(delivered.model_dump())


async def test_a_failed_delivery_is_recorded_as_a_failure(
    session, storage, finalized, lawyer, client
):
    ecopy = DocumentEcopy(session, FailingEmail())
    request = await ecopy.request(as_auth(client), finalized)
    await ecopy.approve(as_auth(lawyer), finalized, request.id)

    [failed] = await visible(session, lawyer, outcome=OUTCOME_FAILURE)

    assert failed.action == "ecopy.delivery_failed"
    assert failed.details == {"error": "provider_error"}


async def test_the_client_added_to_a_document_sees_it(
    session, sharing, intake, lawyer, client
):
    doc = await intake.open_document(as_auth(lawyer), "Lease")
    await sharing.add_party(as_auth(lawyer), doc.document_id, client.email)

    [event] = await visible(session, client)

    assert event.action == "sharing.party_added"
    assert event.actor.id == lawyer.id


async def test_accepting_an_invitation_notifies_the_owner_once(
    session, sharing, intake, lawyer, client
):
    doc = await intake.open_document(as_auth(lawyer), "Lease")
    party = await sharing.add_party(as_auth(lawyer), doc.document_id, client.email)

    await sharing.respond_to_invitation(as_auth(client), party.id, accept=True)

    [event] = await visible(session, lawyer, action="sharing.invitation_accepted")
    assert (event.actor.id, event.notified) == (client.id, True)
    assert len(await notifications(session, lawyer, NotificationType.INVITATION_RESPONDED)) == 1


async def test_deactivating_an_account_is_firm_wide_and_tells_the_account(
    session, lawyer, other_lawyer, client
):
    admin = AdminService(session, NoEmail())

    await admin.set_user_active(lawyer.id, client.id, False)
    await admin.set_user_active(lawyer.id, client.id, True)

    # Every lawyer runs the admin panel, so every lawyer sees its activity.
    assert actions(await visible(session, other_lawyer, module="admin")) == [
        "admin.user_reactivated",
        "admin.user_deactivated",
    ]
    assert len(await notifications(session, client, NotificationType.ACCOUNT_STATUS_CHANGED)) == 2


async def test_a_system_event_has_no_actor(session, lawyer):
    await AuditTrail(session).record(
        action="integrity.live_file_tampered",
        module=MODULE_INTEGRITY,
        description="Signed copy changed",
        owner_id=lawyer.id,
        outcome=OUTCOME_FAILURE,
    )

    [event] = await visible(session, lawyer)

    assert (event.actor.type, event.actor.id, event.actor.removed) == ("system", None, False)


async def test_notice_and_event_are_one_write(session, lawyer, client):
    await AuditTrail(session).record(
        action="admin.role_changed",
        module="admin",
        description="Role changed to lawyer",
        actor=lawyer,
        subject_id=client.id,
        notify=Notice(
            user_id=client.id,
            type=NotificationType.ACCOUNT_ROLE_CHANGED,
            title="Role changed",
            body="You are now a lawyer.",
        ),
    )
    await session.flush()

    [note] = await notifications(session, client, NotificationType.ACCOUNT_ROLE_CHANGED)
    stored = (await session.execute(select(AuditEvent))).scalar_one()
    assert stored.notification_id == note.id


async def test_sensitive_details_are_dropped(session, lawyer):
    await AuditTrail(session).record(
        action="auth.sign_in",
        module="auth",
        description="Signed in",
        actor=lawyer,
        owner_id=lawyer.id,
        details={"password": "hunter2", "access_token": "jwt", "email": "a@b.c", "ok": 1},
    )

    [event] = await visible(session, lawyer)

    assert event.details == {"ok": 1}


# === Processing outcome (worker) ===


async def test_processing_outcome_is_a_system_event_with_its_notification(
    session, intake, lawyer, open_book
):
    from app.celery_tasks.notifications import record_processing_outcome

    doc = await intake.upload_signed(as_auth(lawyer), real_pdf("deed"), "Deed", open_book.id)

    await record_processing_outcome(
        session, str(lawyer.id), "Deed", str(doc.document_id), "failed"
    )

    [event] = await visible(session, lawyer, module="processing")
    assert (event.action, event.outcome, event.actor.type, event.notified) == (
        "processing.failed",
        "failure",
        "system",
        True,
    )


# === Scope ===


async def test_other_lawyers_and_clients_do_not_see_a_lawyers_documents(
    session, finalized, lawyer, other_lawyer
):
    stranger = await _make_user(session, "user", "stranger")

    assert await visible(session, other_lawyer) == []
    assert await visible(session, stranger) == []


async def test_a_client_does_not_see_firm_wide_events(session, lawyer, client):
    await AuditTrail(session).record(
        action="integrity.anchored_record_missing",
        module=MODULE_INTEGRITY,
        description="An anchored record is missing",
        visibility=VISIBILITY_LAWYERS,
    )

    assert await visible(session, client) == []
    assert len(await visible(session, lawyer)) == 1


# === Retention ===


async def test_an_event_outlives_its_actor(session, lawyer):
    gone = await _make_user(session, "user", "gone")
    await AuditTrail(session).record(
        action="auth.sign_out",
        module="auth",
        description="Signed out",
        actor=gone,
        owner_id=lawyer.id,
    )
    await session.flush()
    await session.delete(gone)
    await session.flush()

    [event] = await visible(session, lawyer)

    assert (event.actor.id, event.actor.role, event.actor.name, event.actor.removed) == (
        gone.id,
        "user",
        None,
        True,
    )


async def test_events_cannot_be_changed_or_deleted(session, lawyer):
    await AuditTrail(session).record(
        action="auth.sign_out", module="auth", description="Signed out", actor=lawyer
    )
    await session.flush()

    with pytest.raises(DBAPIError, match="append-only"):
        async with session.begin_nested():
            await session.execute(update(AuditEvent).values(description="nothing"))
    with pytest.raises(DBAPIError, match="append-only"):
        async with session.begin_nested():
            await session.execute(text("DELETE FROM audit_events"))
    with pytest.raises(DBAPIError, match="append-only"):
        async with session.begin_nested():
            await session.execute(text("TRUNCATE audit_events"))


async def test_an_operator_purge_is_allowed_only_in_maintenance(session, lawyer):
    await AuditTrail(session).record(
        action="auth.sign_out", module="auth", description="Signed out", actor=lawyer
    )
    await session.flush()

    async with session.begin_nested():
        await session.execute(text("SET LOCAL lexchain.audit_maintenance = 'on'"))
        await session.execute(text("DELETE FROM audit_events"))

    assert await visible(session, lawyer) == []


# === Paging and filters ===


async def record_n(session, user, n: int) -> None:
    trail = AuditTrail(session)
    for i in range(n):
        await trail.record(
            action="auth.sign_in",
            module="auth",
            description=f"Signed in #{i}",
            actor=user,
            owner_id=user.id,
        )
        await session.flush()


async def test_pages_walk_every_event_once_newest_first(session, lawyer):
    await record_n(session, lawyer, 5)
    service = AuditQueryService(session)

    seen, cursor = [], None
    while True:
        page = await service.list(as_auth(lawyer), AuditFilters(), 2, cursor)
        seen += [e.description for e in page.events]
        cursor = page.next_cursor
        if cursor is None:
            break

    assert seen == [f"Signed in #{i}" for i in (4, 3, 2, 1, 0)]


async def test_a_new_event_does_not_shift_the_next_page(session, lawyer):
    await record_n(session, lawyer, 3)
    service = AuditQueryService(session)
    first = await service.list(as_auth(lawyer), AuditFilters(), 2)

    await record_n(session, lawyer, 1)
    second = await service.list(as_auth(lawyer), AuditFilters(), 2, first.next_cursor)

    assert [e.description for e in second.events] == ["Signed in #0"]


async def test_a_bad_cursor_is_refused(session, lawyer):
    with pytest.raises(BadRequestError):
        await AuditQueryService(session).list(
            as_auth(lawyer), AuditFilters(), 10, "not-a-cursor"
        )


async def test_search_matches_the_description_literally(session, lawyer):
    await record_n(session, lawyer, 2)

    assert [e.description for e in await visible(session, lawyer, q="in #1")] == [
        "Signed in #1"
    ]
    assert await visible(session, lawyer, q="%") == []


# === Route ===


async def get(session, user, path: str) -> httpx.Response:
    async def same_session():
        yield session

    app.dependency_overrides[get_db] = same_session
    if user is not None:
        app.dependency_overrides[get_current_user] = lambda: as_auth(user)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        ) as http:
            return await http.get(path)
    finally:
        app.dependency_overrides.clear()


async def test_the_route_lists_events_for_the_caller(session, intake, lawyer):
    await intake.open_document(as_auth(lawyer), "Deed")

    r = await get(session, lawyer, "/audit/events?limit=1&module=documents")

    assert r.status_code == 200
    body = r.json()
    assert body["limit"] == 1 and body["next_cursor"] is None
    assert body["events"][0]["action"] == "document.open"
    assert set(body["events"][0]["actor"]) == {"type", "id", "role", "name", "removed"}


async def test_the_route_needs_a_signed_in_caller(session):
    assert (await get(session, None, "/audit/events")).status_code in (401, 403)


async def test_the_route_refuses_an_unknown_module(session, lawyer):
    assert (await get(session, lawyer, "/audit/events?module=nope")).status_code == 422


async def test_there_is_no_way_to_change_an_event_through_the_api():
    methods = {
        m
        for route in app.routes
        if getattr(route, "path", "").startswith("/audit")
        for m in getattr(route, "methods", set())
    }
    assert methods <= {"GET", "HEAD"}



# === Auth ===


@pytest.fixture
def auth(monkeypatch, session):
    from types import SimpleNamespace

    from supabase import AuthApiError

    from app.features.auth import service as auth_service
    from app.features.auth.service import AuthService
    from tests.features.auth.test_password_recovery import FakeGoTrue

    def refuse(params):
        raise AuthApiError("Invalid login credentials", 400, None)

    fake = FakeGoTrue()
    fake.sign_in_with_password = refuse
    monkeypatch.setattr(
        auth_service, "build_supabase_auth_client", lambda: SimpleNamespace(auth=fake)
    )
    monkeypatch.setattr(
        auth_service, "get_supabase_admin", lambda: SimpleNamespace(auth=fake)
    )
    return AuthService(session)


async def test_a_failed_sign_in_is_kept_and_shown_to_the_account(session, auth, lawyer):
    from app.features.auth.schemas import SignInRequest
    from app.shared.errors.exceptions import UnauthorizedError

    lawyer.email = "lawyer@firm.ph"  # SignInRequest refuses the test domain
    await session.flush()

    with pytest.raises(UnauthorizedError):
        await auth.sign_in(SignInRequest(email=lawyer.email, password="Wrong-pass1!"))
    # The request rolls back on the error; the attempt was committed first.
    await session.rollback()

    [event] = await visible(session, lawyer)
    assert (event.action, event.outcome, event.actor.type, event.actor.id) == (
        "auth.sign_in",
        "failure",
        "anonymous",
        None,
    )


async def test_a_password_reset_tells_the_account(session, auth):
    user = await _make_user(session, "user", "reset")
    user.supabase_user_id = "sb-user-1"  # what FakeGoTrue's link resolves to
    await session.flush()

    await auth.reset_password("link-1", "New-password1!")

    [event] = await visible(session, user)
    assert (event.action, event.notified) == ("auth.password_reset", True)
    assert len(await notifications(session, user, NotificationType.PASSWORD_CHANGED)) == 1
