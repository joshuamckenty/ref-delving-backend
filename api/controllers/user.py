from http import HTTPStatus
from os import environ
from typing import Dict, Optional

from fastapi import APIRouter, Body, Depends, Security
from fastapi.responses import JSONResponse

from api.controllers.depends import (get_db_session, get_delving_user,
                                     get_guest_auth0_user, implicit_scheme)
from api.models.folio import Folio
from api.models.post import Post
from api.models.user import User
from api.utils import heaptrack

from .. import auth
from ..auth import DelvingAuth0User, get_auth0_sdk

router = APIRouter(dependencies=[Depends(implicit_scheme)], tags=["user"])
public_router = APIRouter(tags=["user"])


@router.get("/user/start")
async def user_start(
    auth0_user: Optional[DelvingAuth0User] = Security(get_guest_auth0_user),
        user: User = Depends(get_delving_user)):
    return {"user": user, "auth0_user": auth0_user}


@router.post("/user/upload")
async def user_upload(
        files_metadata: list,
        user: User = Depends(get_delving_user),
        session=Depends(get_db_session)):

    # PRAGMA: doing something known ugly here. -ccm
    # files_metadata is a list of dicts for each file uploaded
    # if present the folio name is repeated in every element of the list.
    # this is slightly ugly, but it's al-dente.  -ccm

    folio_name = ""
    if "folio_name" in files_metadata[0]:
        folio_name = files_metadata[0]["folio_name"]
    else:
        folio_name = files_metadata[0]["name"]
    folio = Folio.create_folio(session, user, folio_name)
    for file_metadata in files_metadata:
        post = Post.create_pending_post(session, user, filename=file_metadata["name"], hash=file_metadata["hash"])
        folio.claim_post(post)
        folio.add_message_to_post(post, file_metadata["message"]) if file_metadata["message"] else None
    heaptrack("upload-started", user.email)
    policy = user.generate_upload_policy(files_metadata[0]["name"])
    return {"status": "ready to upload created", "folio": folio.dict(by_alias=True, exclude={"posts": True}), "form": policy}


@router.patch("/user/me")
async def user_update(
    user: User = Depends(get_delving_user),
    user_data: Dict = Body(...),
):
    if len(user_data) != 1 or "username" not in user_data:
        return JSONResponse(
            status_code=400, content={"message": "Only username key is allowed"}
        )
    user.username = user_data["username"]
    user.save()
    return {"user": user}


@router.get("/user/usernames")
async def check_if_username_available(check: str, session=Depends(get_db_session)):
    (available, reason) = User.candidate_username_is_valid(session, check)
    suggested_username = (
        User.suggest_available_username(session, check) if "profanity" not in reason else ""
    )
    return JSONResponse(
        status_code=HTTPStatus.OK if available else HTTPStatus.CONFLICT,
        content={
            "available": available,
            "reason": reason,
            "suggested_username": suggested_username,
        },
    )


@router.get("/user/me/reset_password")  # NB: hyphens("-") prefered as separators.
async def generate_password_reset_link(
        user: User = Depends(get_delving_user)):
    mgmt_token = auth.get_admin_mgmt_token()
    try:
        return JSONResponse(status_code=200, content={
            "url": auth.generate_password_reset_link(mgmt_token, user.auth0id)
        })
    except Exception as e:
        return JSONResponse(status_code=e.status_code, content={"message": e.message})


@router.get("/task/user/add-sample-folios/{user_id}")
async def task_add_sample_folio(
    user_id,
    session=Depends(get_db_session)
):
    if environ.get("NEW_USER_COPY_FOLIOS_FROM_USER_WITH_EMAIL", "") == "":
        return JSONResponse(
            status_code=HTTPStatus.OK,
            content={"detail": 'No sample user'},
        )

    sample_user_email = environ.get("NEW_USER_COPY_FOLIOS_FROM_USER_WITH_EMAIL")
    sample_user = User.get_by_email(session, sample_user_email)
    if sample_user is None:
        return JSONResponse(
            status_code=HTTPStatus.OK,
            content={"detail": 'No sample folios.'},
        )

    user = User.get_by(session=session, user_id=user_id)
    if user is None or len(user.folios()) > 0:
        return JSONResponse(
            status_code=HTTPStatus.OK,
            content={"detail": 'No target user or the user already has folios.'},
        )

    sample_user_folios = Folio.get_for_current_user(session=session, current_user=sample_user)
    for folio in sample_user_folios:
        folio_copy = Folio.create_folio_from_folio(session, folio, user, skip_usage=True)
        user.claim_folio(folio_copy)

    return JSONResponse(
        status_code=HTTPStatus.OK,
        content={"detail": 'The sample user folios have been added to the user folio list.'},
    )
