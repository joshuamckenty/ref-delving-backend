import csv
import hashlib
import logging
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from os import environ
from typing import Dict, Optional

import httpx
from auth0.v3.exceptions import Auth0Error
from auth0.v3.management import UsersByEmail
from fastapi import APIRouter, Body, Depends, Security
from fastapi.responses import JSONResponse, Response
from jose import jwt

from api.comms import (send_collab_invite_email, send_invite_email,
                       try_webhook_announce, webhook_announce)
from api.controllers.depends import (get_auth0_user, get_db_session,
                                     get_delving_user, implicit_scheme)
from api.models.account import (ENTERPRISE_ACCOUNT, FREE_ACCOUNT,
                                INDIVIDUAL_ACCOUNT, TEAM_ACCOUNT)
from api.models.collaborator import COLLABORATOR_STATUS
from api.models.folio import Folio
from api.models.user import ROLES, User
from api.utils import heaptrack

from ..auth import (DelvingAuth0User, add_auth0_role, create_auth0_user,
                    generate_password_reset_link, get_admin_mgmt_token,
                    get_auth0_sdk)

INVITE_TOKEN_EXPIRY_DAYS = 14

router = APIRouter(dependencies=[Depends(implicit_scheme)], tags=["invite"])
public_router = APIRouter(tags=["invite"])
DELVING_BETA_INVITE_CODE = ["#REF", "friend-of-amy", "friend-of-josh", "clean-copy", "VLOOKUP",
                            "sloan-rocks", "ehlist", "ycfounders", "wilbe-bsf", "cypress-test-invite", "supply-chain",
                            "solutions", "sales", "sandbox-diff", "sandbox-compare", "sandbox-home", "sandbox-clean-copy"]


def generate_token(email, name=None):
    return jwt.encode(
        {
            "exp": datetime.now(tz=timezone.utc) + timedelta(days=INVITE_TOKEN_EXPIRY_DAYS),
            "email": email,
            "name": name,
            "inviteFrom": "api-call",
        },
        environ["INVITE_CODE_SECRET"],
    )


def generate_collaboration_token(email, folio_id, role: ROLES):
    return jwt.encode(
        {
            "exp": datetime.now(tz=timezone.utc) + timedelta(days=INVITE_TOKEN_EXPIRY_DAYS),
            "email": email,
            "folio_id": folio_id,
            "role": role.value,
            "inviteFrom": "api-call",
        },
        environ["INVITE_CODE_SECRET"],
    )


def decode_token(token):
    return jwt.decode(token, environ["INVITE_CODE_SECRET"])


@router.get("/invite")
async def get_invite(
    email: str,
    name: Optional[str],
    customization: Optional[str] = None,
    auth0_user: DelvingAuth0User = Security(
        get_auth0_user, scopes=["admin:invites"]
    ),
    sending_user: User = Depends(get_delving_user),
    session=Depends(get_db_session)
):

    message = "User invite created and sent."
    user = User.get_by_email(session, email)
    if user is not None and user.waitlist_signup_timestamp is not None:
        message = "User found on waitlist, updating"
        user.invited_timestamp = datetime.utcnow().isoformat()
        user.save()

    token = generate_token(email, name)
    url = f"{environ['APP_BASE_URL']}/accept?token={token}"

    send_invite_email(sending_user.name, customization, url, email)

    return JSONResponse(
        status_code=200,
        content={"token": token, "url": f"Email sent with token directly. For chat, share this as well: {url}", "email": email, "message": message},
    )


@router.get("/invite/check")
async def check_invite(code: str):
    if code in DELVING_BETA_INVITE_CODE:
        return JSONResponse(status_code=200, content={"message": "Valid invite token"})
    else:
        return JSONResponse(status_code=400, content={"message": "Invalid invite token"})


@router.get("/signup")
async def signup(name: str, email: str, code: str, referrer: Optional[str] = None):
    if code not in DELVING_BETA_INVITE_CODE:
        return JSONResponse(status_code=400, content={"message": "Invalid invite token"})

    if referrer:
        try_webhook_announce(name, email, f'New signup via {referrer}')
        heaptrack(f'signup-via-{referrer}', email)

    token = generate_token(email, name)
    url = f"{environ['APP_BASE_URL']}/accept?token={token}"
    send_invite_email(from_user="Delving Admin", customization="", accept_url=url, to_user_email=email)
    return JSONResponse(status_code=200, content={"message": "Signup successful, check your email to confirm"})


@public_router.get("/accept")
async def accept_invite(token: str):
    reset_password_url = process_invite(token)
    return {"reset_password_url": reset_password_url}


def process_invite(token):
    token_dict = decode_token(token)
    mgmt_token = get_admin_mgmt_token()
    new_user_id = None
    user_response = UsersByEmail(
        environ["AUTH0_DOMAIN"], mgmt_token
    ).search_users_by_email(token_dict["email"])
    if user_response:
        new_user_id = user_response[0]["user_id"]
    else:
        new_user_id = create_auth0_user(
            mgmt_token, token_dict["email"], token_dict["name"]
        )
    add_auth0_role(mgmt_token, new_user_id, environ["BETA_ROLE_ID"])
    next_step_url = ""
    try:
        next_step_url = generate_password_reset_link(mgmt_token, new_user_id)
    except Auth0Error as e:
        print("Failed to generate password reset link for new user, redirecting to login instead...")
        next_step_url = f"{environ['APP_BASE_URL']}/api/auth/login"
    return next_step_url


@router.get("/waitlist")
async def export_waitlist(
    format: Optional[str] = "json",
    auth0_user: DelvingAuth0User = Security(
        get_auth0_user, scopes=["admin:invites"]
    ),
    session=Depends(get_db_session)
):

    waitlisted_users = User.get_waitlisted_users(session)
    if format == "json":
        json = {
            "users": [
                {"name": user.name, "email": user.email} for user in waitlisted_users
            ]
        }
        return JSONResponse(status_code=200, content=json)
    elif format == "csv":
        csv_file = "name,email\n"
        for user in waitlisted_users:
            csv_file += f"{user.name},{user.email}\n"

        return Response(
            csv_file,
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="delving-waitlist.csv"'
            },
        )


@public_router.post("/waitlist")
async def user_waitlist_add(payload: Dict = Body(...), session=Depends(get_db_session)):

    try:
        [name, email] = payload.values()

        if User.get_by_email(session, email) is not None:
            return JSONResponse(
                status_code=409, content={"message": "Email already signed up"}
            )

        username = User.generate_username_from_string(session, name)
        timestamp = datetime.utcnow().isoformat()
        user = User.create_user(
            session=session,
            username=username,
            email=email,
            name=name,
            waitlist_signup_timestamp=timestamp,
        )
        try:
            webhook_announce(username, email)
        except Exception as e:
            pass
        return JSONResponse(
            status_code=201, content={"message": "Waitlist signup successful"}
        )
    except Exception as e:
        logging.exception(e)
        return JSONResponse(
            status_code=400, content={"message": "Waitlist signup failed"}
        )


@router.get("/invite/folio/{folio_id}")
async def get_collaboration_invite(
    folio_id: str,
    email: str,
    role: Optional[str] = None,
    user: User = Depends(get_delving_user),
    session=Depends(get_db_session)
):

    folio = Folio.get_by_id(session, folio_id)

    if user.user_id != folio.user_id:
        return JSONResponse(status_code=HTTPStatus.FORBIDDEN, content={"message": "You don't have permission to share this folio."})

    if email == "":
        return JSONResponse(status_code=HTTPStatus.BAD_REQUEST, content={"message": "This is not a valid email address."})

    if user.email == email:
        return JSONResponse(status_code=HTTPStatus.BAD_REQUEST, content={"message": "You can't invite yourself to a folio you own."})

    if role is None:
        return JSONResponse(status_code=HTTPStatus.BAD_REQUEST, content={"message": "You must specify a role."})

    try:
        role = ROLES.from_str(role)
    except ValueError:
        return JSONResponse(status_code=HTTPStatus.BAD_REQUEST, content={"message": "Invalid role."})

    if role.value in [ROLES.CONTRIBUTOR.value, ROLES.EDITOR.value] and not any(
            [x in [INDIVIDUAL_ACCOUNT, TEAM_ACCOUNT, ENTERPRISE_ACCOUNT] for x in user.plan_types]
    ):
        return JSONResponse(status_code=HTTPStatus.FORBIDDEN, content={"message": "Your current plan does not support contributor or editor roles."})

    invited_user = User.get_by_email(session, email, create_if_missing=True)
    if invited_user.user_id == user.user_id:
        raise Exception("Folio owner cannot be added as collaborator")
    collaborator = folio.invite_collaborator(invited_user, role)

    if collaborator.status == COLLABORATOR_STATUS.ACCEPTED:
        return JSONResponse(
            status_code=HTTPStatus.CONFLICT,
            content={
                "message": f"{email} is already contributing to this folio.",
                "role": collaborator.role.value,
                "status": collaborator.status.value
            })

    collaboration_token = generate_collaboration_token(collaborator.email, folio.folio_id, role)
    url = f"/accept/collaboration/{user.username}/{folio.slug}?token={collaboration_token}"

    full_url = F"{environ['APP_BASE_URL']}{url}"

    if not collaborator.is_new:
        if collaborator.role != role:
            collaborator = folio.update_collaborator_role(invited_user, role)
            if invited_user.auth0id is None:
                send_collab_invite_email(full_url, user, email, new_user=True)
            else:
                send_collab_invite_email(full_url, user, email)
        return JSONResponse(
            status_code=HTTPStatus.CONFLICT,
            content={
                "message": f"You've already invited {email} to collaborate on this folio. \
                    You can send them this new invitation if the previous one expired.",
                "status": collaborator.status.value,
                "role": collaborator.role.value,
                "email": collaborator.email,
                "token": collaboration_token,
                "url": url
            })

    if invited_user.auth0id is None:
        send_collab_invite_email(full_url, user, email, new_user=True)
    else:
        send_collab_invite_email(full_url, user, email)

    heaptrack("added-collaborator", user.email)

    return JSONResponse(
        status_code=HTTPStatus.OK,
        content={
            "token": collaboration_token,
            "url": url,
            "status": collaborator.status.value,
            "role": collaborator.role.value,
            "email": collaborator.email,
            "message": f"{email} was invited successfully."},
    )


@router.patch("/accept/collaboration")
async def accept_collaboration_by_id(
        folio_id: str,
        data: Dict = Body(...),
        invited_user: User = Depends(get_delving_user),
        session=Depends(get_db_session)):
    status = COLLABORATOR_STATUS.from_str(data["status"])
    target_folio = Folio.get_by(session=session, folio_id=folio_id)
    try:
        collaborator = target_folio.update_collaborator_status(invited_user, status=status)
        body = collaborator.dict()
        if status == COLLABORATOR_STATUS.DECLINED:
            return JSONResponse(status_code=HTTPStatus.OK, content=collaborator.dict())
    except Exception:
        return JSONResponse(status_code=HTTPStatus.NOT_FOUND, content={"message": "Folio or user is invalid or not found"})
    return JSONResponse(status_code=HTTPStatus.OK, content=body)


@public_router.patch("/accept/collaboration/{folio_owner_username}/{folio_slug}")
async def accept_collaboration_invite(
        folio_owner_username: str,
        folio_slug: str,
        data: Dict = Body(...),
        session=Depends(get_db_session)):

    token = data["token"]
    status = COLLABORATOR_STATUS.from_str(data["status"])
    token_dict = decode_token(token)

    owner = User.get_by_username(session, folio_owner_username)
    target_folio = Folio.get_from_slug(session, folio_slug, owner.user_id)
    if target_folio.folio_id != token_dict["folio_id"]:
        return JSONResponse(status_code=HTTPStatus.BAD_REQUEST, content={"message": "folio_id in token doesn't match url"})
    if status not in [COLLABORATOR_STATUS.ACCEPTED, COLLABORATOR_STATUS.DECLINED]:
        return JSONResponse(status_code=HTTPStatus.BAD_REQUEST, content={"message": "Invalid status"})

    invited_user = User.get_by_email(session, token_dict["email"])
    if not invited_user:
        return JSONResponse(status_code=HTTPStatus.BAD_REQUEST, content={"message": "Invited user not found"})

    body = None
    try:
        collaborator = target_folio.update_collaborator_status(invited_user, status=status)
        body = collaborator.dict()
        if status == COLLABORATOR_STATUS.DECLINED:
            return JSONResponse(status_code=HTTPStatus.OK, content=collaborator.dict())
    except Exception:
        return JSONResponse(status_code=HTTPStatus.NOT_FOUND, content={"message": "Token or user is invalid or not found"})

    if invited_user.auth0id is None:
        mgmt_token = get_admin_mgmt_token()
        new_user_id = None
        user_response = UsersByEmail(environ["AUTH0_DOMAIN"], mgmt_token).search_users_by_email(token_dict["email"])
        if user_response:
            new_user_id = user_response[0]["user_id"]
        else:
            new_user_id = create_auth0_user(
                mgmt_token, token_dict["email"], token_dict["email"]
            )
        add_auth0_role(mgmt_token, new_user_id, environ["BETA_ROLE_ID"])
        invited_user.auth0id = new_user_id
        invited_user.name = token_dict["email"]
        invited_user.save()

        next_step_url = ""
        result_url = f"{environ['APP_BASE_URL']}/{folio_owner_username}/{folio_slug}"
        try:
            next_step_url = generate_password_reset_link(mgmt_token, new_user_id)
        except Auth0Error as e:
            next_step_url = f"{environ['APP_BASE_URL']}/api/auth/login"
        body = {**body, "next_step_url": next_step_url, "result_url": result_url}
    return JSONResponse(status_code=HTTPStatus.OK, content=body)
