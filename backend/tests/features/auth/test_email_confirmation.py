"""Sign-up confirmation links land on the frontend's verify page, and only a
link GoTrue accepts counts as a confirmed address."""

import uuid
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select
from supabase import AuthApiError

from app.core import settings
from app.features.audit.constants import AUTH_EMAIL_VERIFIED, OUTCOME_FAILURE
from app.features.audit.models import AuditEvent
from app.features.auth import service as auth_service
from app.features.auth.dependencies import get_auth_service
from app.features.auth.schemas import MessageResponse, SignUpRequest
from app.features.auth.service import AuthService
from app.features.users.models import User
from app.infrastructure.cache import limiter
from app.main import app
from app.shared.errors.exceptions import BadGatewayError, BadRequestError
from tests.features.auth.test_password_recovery import FakeGoTrue

CONFIRM = {"email_redirect_to": settings.EMAIL_CONFIRM_REDIRECT}


class SignUpGoTrue(FakeGoTrue):
    def sign_up(self, credentials):
        self.calls.append(("sign_up", credentials))
        user = SimpleNamespace(id=str(uuid.uuid4()), email=credentials["email"])
        return SimpleNamespace(user=user, session=None)

    def resend(self, credentials):
        self._record("resend")(credentials)


@pytest.fixture
def gotrue(monkeypatch):
    fake = SignUpGoTrue()
    client = SimpleNamespace(auth=fake)
    monkeypatch.setattr(auth_service, "build_supabase_auth_client", lambda: client)
    monkeypatch.setattr(
        auth_service, "get_supabase_admin", lambda: SimpleNamespace(auth=fake)
    )
    return fake


@pytest.fixture
def service(gotrue, session):
    return AuthService(session=session)


@pytest.fixture
async def unverified(session) -> User:
    """The account verify_otp's fake answers for."""
    user = User(
        supabase_user_id="sb-user-1",
        email="new@firm.ph",
        f_name="New",
        l_name="Client",
        role="user",
        is_active=True,
        is_email_verified=False,
    )
    session.add(user)
    await session.flush()
    return user


async def events(session, action) -> list[AuditEvent]:
    result = await session.execute(select(AuditEvent).where(AuditEvent.action == action))
    return list(result.scalars().all())


# === The link points at the verify page ===


async def test_sign_up_sends_the_confirmation_link_to_the_verify_page(
    service, gotrue
):
    await service.sign_up(
        SignUpRequest(
            email="new@firm.ph",
            password="Str0ngPassword!",
            f_name="New",
            l_name="Client",
        )
    )

    [(_, credentials)] = gotrue.calls
    assert credentials["options"] == CONFIRM


async def test_signing_up_a_taken_email_is_a_400_not_a_500(
    service, gotrue, unverified, monkeypatch
):
    # GoTrue's anti-enumeration answer: a fake user with a random id and no
    # identities, instead of an "already registered" error.
    monkeypatch.setattr(
        gotrue,
        "sign_up",
        lambda credentials: SimpleNamespace(
            user=SimpleNamespace(
                id=str(uuid.uuid4()), email=credentials["email"], identities=[]
            ),
            session=None,
        ),
    )

    with pytest.raises(BadRequestError, match="already registered"):
        await service.sign_up(
            SignUpRequest(
                email=unverified.email,
                password="Str0ngPassword!",
                f_name="New",
                l_name="Client",
            )
        )


async def test_a_resent_link_goes_to_the_same_page(service, gotrue):
    await service.resend_verification_email("new@firm.ph")

    assert gotrue.calls == [
        ("resend", {"type": "signup", "email": "new@firm.ph", "options": CONFIRM})
    ]


# === Verifying the link ===


async def test_a_good_link_verifies_the_account_and_sends_them_to_sign_in(
    service, gotrue, session, unverified
):
    result = await service.verify_email("hash-1")

    assert isinstance(result, MessageResponse)
    assert "sign in" in result.message.lower()
    assert gotrue.calls == [
        ("verify_otp", {"type": "email", "token_hash": "hash-1"}),
        # The link proves the inbox; it does not sign anyone in.
        ("sign_out", "link-jwt", "local"),
    ]
    await session.refresh(unverified)
    assert unverified.is_email_verified is True
    [event] = await events(session, AUTH_EMAIL_VERIFIED)
    assert event.owner_id == unverified.id
    assert "hash-1" not in str(event.details)


async def test_a_link_works_once(service, gotrue, unverified):
    await service.verify_email("hash-1")

    with pytest.raises(BadRequestError) as refused:
        await service.verify_email("hash-1")

    assert "invalid or has expired" in refused.value.message


@pytest.mark.parametrize(
    "error", ["Token has expired or is invalid", "Email link is invalid or has expired"]
)
async def test_an_expired_or_invalid_link_offers_a_new_one_not_success(
    service, gotrue, session, unverified, error
):
    gotrue.fail_with["verify_otp"] = AuthApiError(error, 403, None)

    with pytest.raises(BadRequestError) as refused:
        await service.verify_email("hash-1")

    assert "new verification" in refused.value.message.lower()
    await session.refresh(unverified)
    assert unverified.is_email_verified is False
    [event] = await events(session, AUTH_EMAIL_VERIFIED)
    assert event.outcome == OUTCOME_FAILURE


async def test_gotrue_being_down_is_not_blamed_on_the_link(service, gotrue):
    gotrue.fail_with["verify_otp"] = ConnectionError("gotrue down")

    with pytest.raises(BadGatewayError):
        await service.verify_email("hash-1")


async def test_verification_stands_if_closing_the_link_session_fails(
    service, gotrue, session, unverified
):
    gotrue.fail_with["sign_out"] = ConnectionError("gotrue down")

    await service.verify_email("hash-1")

    await session.refresh(unverified)
    assert unverified.is_email_verified is True


# === HTTP contract ===


class FakeAuth:
    def __init__(self):
        self.calls = []

    async def verify_email(self, token_hash):
        self.calls.append(token_hash)
        return MessageResponse(message="verified")


@pytest.fixture
async def http():
    limiter.reset()
    fake = FakeAuth()
    app.dependency_overrides[get_auth_service] = lambda: fake
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        ) as client:
            client.fake = fake
            yield client
    finally:
        app.dependency_overrides.clear()
        limiter.reset()


async def test_verify_endpoint_passes_the_link_token_through(http):
    response = await http.post("/auth/verify-email", json={"token_hash": "hash-1"})

    assert response.status_code == 200
    assert http.fake.calls == ["hash-1"]


async def test_verify_endpoint_needs_a_token(http):
    response = await http.post("/auth/verify-email", json={"token_hash": ""})

    assert response.status_code == 422
    assert http.fake.calls == []


async def test_verify_endpoint_is_throttled(http):
    codes = [
        (await http.post("/auth/verify-email", json={"token_hash": "h"})).status_code
        for _ in range(6)
    ]

    assert codes == [200] * 5 + [429]


def test_the_operation_is_documented():
    op = app.openapi()["paths"]["/auth/verify-email"]["post"]

    assert {"200", "400", "422", "429", "502"} <= set(op["responses"])
