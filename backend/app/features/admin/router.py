from fastapi import APIRouter, Depends, Query, status, Request
import uuid
from app.infrastructure.security.dependencies import AuthenticatedUser, require_lawyer
from .service import AdminService
from .dependencies import (
    get_admin_service, get_chain_reconciliation, get_snapshot_archive,
)
from app.features.audit import AuditTrail
from app.features.audit.constants import (
    ADMIN_BACKUPS_VERIFIED,
    ADMIN_CHAIN_RECONCILED,
    MODULE_ADMIN,
    OUTCOME_FAILURE,
    OUTCOME_SUCCESS,
    RESOURCE_BACKUPS,
    RESOURCE_CHAIN,
    VISIBILITY_LAWYERS,
)
from app.features.audit.dependencies import get_audit_trail
from app.features.blockchain.reconciliation import ChainReconciliation
from app.features.blockchain.schemas import ChainReconcileResponse
from app.features.snapshot.backups import SnapshotArchive
from app.features.snapshot.schemas import BackupVerificationResponse
from .schemas import (
    CreateInvitationRequest, InvitationResponse,
    InvitationListResponse, AdminDashboardResponse, AdminUserListResponse,
    AdminUserResponse, SetUserActiveRequest,
)


router = APIRouter(prefix="/admin", tags=["Admin"])
@router.get(
    "/dashboard",
    response_model=AdminDashboardResponse,
    status_code=status.HTTP_200_OK,
    summary="Admin dashboard overview",
    responses={200: {"description": "Dashboard stats"}, 403: {"description": "Not a lawyer"}},
)


async def get_dashboard(
    request: Request,
    current_user: AuthenticatedUser = Depends(require_lawyer),
    service: AdminService = Depends(get_admin_service),
) -> AdminDashboardResponse:
    return await service.get_dashboard()
@router.get(
    "/users",
    response_model=AdminUserListResponse,
    status_code=status.HTTP_200_OK,
    summary="List all users",
    responses={200: {"description": "List of users"}, 403: {"description": "Not a lawyer"}},
)


async def get_all_users(
    request: Request,
    current_user: AuthenticatedUser = Depends(require_lawyer),
    service: AdminService = Depends(get_admin_service),
) -> AdminUserListResponse:
    return await service.get_all_users()
@router.post(
    "/invitations",
    response_model=InvitationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create lawyer invitation",
    description="Create a magic-link invitation. Share the link with the lawyer to sign up.",
    responses={
        201: {"description": "Invitation created"},
        400: {"description": "Invitation already exists"},
        403: {"description": "Not a lawyer"},
    },
)


async def create_invitation(
    request: Request,
    body: CreateInvitationRequest,
    current_user: AuthenticatedUser = Depends(require_lawyer),
    service: AdminService = Depends(get_admin_service),
) -> InvitationResponse:
    return await service.create_invitation(
        body.email, body.role, request, current_user
    )
@router.get(
    "/invitations",
    response_model=InvitationListResponse,
    status_code=status.HTTP_200_OK,
    summary="List all invitations",
    responses={200: {"description": "List of invitations"}, 403: {"description": "Not a lawyer"}},
)


async def get_invitations(
    current_user: AuthenticatedUser = Depends(require_lawyer),
    service: AdminService = Depends(get_admin_service),
) -> InvitationListResponse:
    return await service.get_invitations()
@router.delete(
    "/invitations/{invitation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke an invitation",
    responses={204: {"description": "Revoked"}, 403: {"description": "Not a lawyer"}, 404: {"description": "Not found"}},
)


async def revoke_invitation(
    invitation_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(require_lawyer),
    service: AdminService = Depends(get_admin_service),
):
    await service.revoke_invitation(invitation_id, current_user)


# Added 2026-09-12 16:59 PST — lets a lawyer actually use the is_active guard.
# get_current_user (dependencies.py) and sign_in both refuse inactive accounts,
# but until now nothing could set the flag, so the check could never fire
# outside of a manual database edit.
@router.patch(
    "/users/{user_id}/active",
    response_model=AdminUserResponse,
    status_code=status.HTTP_200_OK,
    summary="Activate or deactivate a user",
    description=(
        "Deactivating blocks the account on its next request and stops it "
        "signing in. You cannot deactivate yourself or the last active lawyer."
    ),
    responses={
        200: {"description": "Account updated"},
        400: {"description": "Would lock out the last lawyer, or is yourself"},
        403: {"description": "Not a lawyer"},
        404: {"description": "User not found"},
    },
)
async def set_user_active(
    user_id: uuid.UUID,
    body: SetUserActiveRequest,
    current_user: AuthenticatedUser = Depends(require_lawyer),
    service: AdminService = Depends(get_admin_service),
) -> AdminUserResponse:
    return await service.set_user_active(
        current_user.user_id, user_id, body.is_active
    )


@router.post(
    "/backups/verify",
    response_model=BackupVerificationResponse,
    status_code=status.HTTP_200_OK,
    summary="Verify document backups",
    description=(
        "Downloads every finalized document's archive and checks it against the "
        "hash anchored on-chain. With `repair=true`, a missing archive is written "
        "from the live signed copy, if the snapshot matches the on-chain hash and "
        "the live copy still matches it. A bad archive is reported, never overwritten. "
        "Each document's current signed copy is also checked against the chain and "
        "reported under `live`; a mismatch is recorded and the lawyer who finalized "
        "the document is notified once per tampered file. Also runs daily without "
        "repair."
    ),
    responses={200: {"description": "Verification summary"}, 403: {"description": "Not a lawyer"}},
)
async def verify_backups(
    repair: bool = Query(False, description="Re-archive missing or bad backups"),
    current_user: AuthenticatedUser = Depends(require_lawyer),
    archive: SnapshotArchive = Depends(get_snapshot_archive),
    audit: AuditTrail = Depends(get_audit_trail),
) -> BackupVerificationResponse:
    report = await archive.verify(repair=repair)
    # Failure means problems were found, not that the check failed to run.
    await audit.record(
        action=ADMIN_BACKUPS_VERIFIED,
        module=MODULE_ADMIN,
        description=(
            f"Verified {report.checked} document backups"
            + (" with repair" if repair else "")
            + f": {len(report.problems)} with problems"
        ),
        actor=current_user,
        resource_type=RESOURCE_BACKUPS,
        visibility=VISIBILITY_LAWYERS,
        outcome=OUTCOME_FAILURE if report.problems else OUTCOME_SUCCESS,
        details={
            "repair": repair,
            "checked": report.checked,
            "problems": len(report.problems),
            "repaired": report.repaired,
        },
    )
    return report


@router.post(
    "/chain/reconcile",
    response_model=ChainReconcileResponse,
    status_code=status.HTTP_200_OK,
    summary="Reconcile the database against the chain",
    description=(
        "Lists every document ID anchored on-chain and checks that its document "
        "and snapshot rows still exist. Checks presence only, and repairs nothing: "
        "a missing row is restored by hand from a database dump. Lawyers are "
        "notified once per finding. `skipped` is true when CHAIN_SCAN_FROM_BLOCK "
        "isn't set. Also runs on a schedule, weekly by default."
    ),
    responses={
        200: {"description": "Reconciliation summary"},
        403: {"description": "Not a lawyer"},
        503: {"description": "The chain could not be read in full; nothing is reported"},
    },
)
async def reconcile_chain(
    current_user: AuthenticatedUser = Depends(require_lawyer),
    reconciliation: ChainReconciliation = Depends(get_chain_reconciliation),
    audit: AuditTrail = Depends(get_audit_trail),
) -> ChainReconcileResponse:
    report = await reconciliation.run()
    await audit.record(
        action=ADMIN_CHAIN_RECONCILED,
        module=MODULE_ADMIN,
        description=(
            "Chain reconciliation skipped: no scan start block"
            if report.skipped
            else f"Reconciled {report.checked} anchored documents: "
            f"{len(report.problems)} with problems"
        ),
        actor=current_user,
        resource_type=RESOURCE_CHAIN,
        visibility=VISIBILITY_LAWYERS,
        outcome=OUTCOME_FAILURE if report.problems else OUTCOME_SUCCESS,
        details={
            "skipped": report.skipped,
            "checked": report.checked,
            "problems": len(report.problems),
        },
    )
    return report
