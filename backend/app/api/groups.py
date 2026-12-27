"""REST endpoints for shared-link collaborative group ordering."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.auth import current_user_session
from app.core.database import get_db
from app.models.identity import User, UserSession
from app.schemas.order import OrderResponse
from app.services import groups as grp_svc

router = APIRouter(prefix="/api/groups", tags=["groups"])


@router.get("", response_model=list[grp_svc.GroupOrderView])
def list_groups(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> list[grp_svc.GroupOrderView]:
    user, _ = us
    return grp_svc.list_my_groups(db, user)


@router.post("", response_model=grp_svc.GroupOrderView, status_code=status.HTTP_201_CREATED)
def create_group(
    body: grp_svc.CreateGroupRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> grp_svc.GroupOrderView:
    user, _ = us
    return grp_svc.create_group(db, user, body)


@router.post("/join", response_model=grp_svc.GroupOrderView)
def join_group(
    body: grp_svc.JoinGroupRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> grp_svc.GroupOrderView:
    user, _ = us
    return grp_svc.join_group(db, user, body)


@router.get("/{group_id}", response_model=grp_svc.GroupOrderView)
def get_group(
    group_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> grp_svc.GroupOrderView:
    user, _ = us
    return grp_svc.get_group(db, user, group_id)


@router.post("/{group_id}/items", response_model=grp_svc.GroupOrderView)
def add_item(
    group_id: str,
    body: grp_svc.AddGroupItemRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> grp_svc.GroupOrderView:
    user, _ = us
    return grp_svc.add_group_item(db, user, group_id, body)


@router.patch("/{group_id}/items/{item_id}", response_model=grp_svc.GroupOrderView)
def update_item(
    group_id: str,
    item_id: str,
    body: grp_svc.UpdateGroupItemRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> grp_svc.GroupOrderView:
    user, _ = us
    return grp_svc.update_group_item_by_id(db, user, group_id, item_id, body.quantity)


@router.delete("/{group_id}/items/{item_id}", response_model=grp_svc.GroupOrderView)
def remove_item(
    group_id: str,
    item_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> grp_svc.GroupOrderView:
    user, _ = us
    return grp_svc.remove_group_item(db, user, group_id, item_id)


@router.post("/{group_id}/confirm", response_model=grp_svc.GroupOrderView)
def confirm_member_order(
    group_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> grp_svc.GroupOrderView:
    user, _ = us
    return grp_svc.confirm_member_order(db, user, group_id)


@router.post("/{group_id}/unconfirm", response_model=grp_svc.GroupOrderView)
def unconfirm_member_order(
    group_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> grp_svc.GroupOrderView:
    user, _ = us
    return grp_svc.unconfirm_member_order(db, user, group_id)


@router.patch("/{group_id}/delivery-mode", response_model=grp_svc.GroupOrderView)
def update_delivery_mode(
    group_id: str,
    body: grp_svc.UpdateDeliveryModeRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> grp_svc.GroupOrderView:
    user, _ = us
    return grp_svc.update_delivery_mode(db, user, group_id, body)


@router.post(
    "/{group_id}/checkout-preview",
    response_model=grp_svc.GroupCheckoutPreviewResponse,
)
def preview_checkout(
    group_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    body: grp_svc.GroupCheckoutPreviewRequest | None = None,
    db: Session = Depends(get_db),  # noqa: B008
) -> grp_svc.GroupCheckoutPreviewResponse:
    user, _ = us
    return grp_svc.preview_group_checkout(db, user, group_id, body)


@router.post(
    "/{group_id}/confirmations/{confirmation_id}/approve",
    response_model=grp_svc.GroupCheckoutPreviewResponse,
)
def approve_checkout(
    group_id: str,
    confirmation_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> grp_svc.GroupCheckoutPreviewResponse:
    user, _ = us
    return grp_svc.approve_group_checkout(db, user, group_id, confirmation_id)


@router.post(
    "/{group_id}/checkout",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
)
def checkout_group(
    group_id: str,
    body: grp_svc.GroupCheckoutRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> OrderResponse:
    user, _ = us
    return grp_svc.checkout_group(db, user, group_id, body)


@router.post("/{group_id}/cancel", response_model=grp_svc.GroupOrderView)
def cancel_group(
    group_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> grp_svc.GroupOrderView:
    user, _ = us
    return grp_svc.cancel_group(db, user, group_id)
