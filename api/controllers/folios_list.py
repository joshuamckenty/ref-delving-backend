from http import HTTPStatus
from typing import List, Optional
from urllib.error import HTTPError

from fastapi import (APIRouter, Depends, File, HTTPException, Security,
                     UploadFile)
from fastapi.responses import JSONResponse
from fastapi_cache.decorator import cache

from api.models.user import User

from ..auth import DelvingAuth0User
from ..models.folio import PERMISSIONS, Folio
from ..models.post import Post
from .depends import (get_auth0_user, get_db_session, get_delving_guest_user,
                      get_delving_user, get_guest_auth0_user, implicit_scheme,
                      target_user)

router = APIRouter(dependencies=[Depends(implicit_scheme)], tags=["folio"])
public_router = APIRouter(tags=["folio"])

NOT_FOUND_ERROR = HTTPException(
    status_code=HTTPStatus.NOT_FOUND,
    detail="This user does not exist or is not public")


@router.get("/my_folios")
@cache(expire=10)
async def my_folios(current_user: User = Depends(get_delving_user)):
    folios_with_permissions = [f.dict_with_role_and_permissions_for_user(
        current_user,
        by_alias=True,
        exclude={'posts': True, 'pending_posts': True}
    ) for f in current_user.folios()]
    return {
        "owner": {
            "user_id": current_user.user_id,
            "picture": current_user.picture,
            "username": current_user.username,
        },
        "folios": folios_with_permissions,
        "role": "owner",
        "permissions": PERMISSIONS.ALL(str=True)
    }


@router.get("/pending_folio_invites")
@cache(expire=10)
async def pending_invites(current_user: User = Depends(get_delving_guest_user)):
    if not current_user:
        return JSONResponse(status_code=HTTPStatus.UNAUTHORIZED, content={"detail": "You are not logged in."})
    folios_with_permissions = [f.dict_with_role_and_permissions_for_user(
        current_user, by_alias=True, exclude={'posts': True, 'pending_posts': True}) for f in current_user.pending_folio_invites()]
    for folio in folios_with_permissions:
        folio["permissions"] = [PERMISSIONS.READ.value]

    return {"folios": folios_with_permissions}


@router.post("/ingest")
async def create_upload_file(
    files: List[UploadFile] = File(...),
    auth0_user: DelvingAuth0User = Security(
        get_auth0_user, scopes=[]
    ),
    session=Depends(get_db_session)
):
    user = User.get_or_create_from_auth0_user(session, auth0_user)
    folio = Folio.create_folio(session, user, files[0].filename)
    for file in files:
        post = Post.create_post_from_file(session, file.file, file.filename, user)
        folio.claim_post(post)
    return {"status": "folios created", "folios": [folio.dict(by_alias=True)]}


@public_router.get("/{username}")
@cache(expire=5)
async def users_folios(
    username: str,
    auth0_user: Optional[DelvingAuth0User] = Security(get_guest_auth0_user),
    current_user: Optional[User] = Depends(get_delving_guest_user),
    target_user: Optional[User] = Depends(target_user),
    session=Depends(get_db_session)
):

    def wrap_folios(folios: List[Folio]):
        # TODO: Permissions "has" will be moving to the controller in an imminent story
        # https://www.pivotaltracker.com/story/show/182614936
        # We should not be just checking for owner permissions here, we might need a model
        # for 'page' where users can be granted permissions on a page.

        is_owner = current_user and target_user.user_id == current_user.user_id

        folios_with_permissions = [f.dict_with_role_and_permissions_for_user(
            current_user, by_alias=True, exclude={'posts': True, 'pending_posts': True}) for f in folios]
        return {
            "owner": {
                "user_id": target_user.user_id,
                "picture": target_user.picture,
                "username": target_user.username,
            },
            "folios": folios_with_permissions,
            "role": "owner" if is_owner else "none",
            "permissions": PERMISSIONS.ALL(str=True) if is_owner else [PERMISSIONS.READ.value]}

    target_user_does_not_exist = target_user is None
    unauthenticated = current_user is None

    if auth0_user and auth0_user.permissions and "admin:super" in auth0_user.permissions and target_user:
        return wrap_folios(target_user.folios())

    if target_user_does_not_exist:
        # PRAGMA - target user does not exist
        raise NOT_FOUND_ERROR
    elif unauthenticated:
        # PRAGMA - no user session / unauthenticated
        public_folios = target_user.public_folios()
        if len(public_folios) == 0:
            raise NOT_FOUND_ERROR
        return wrap_folios(public_folios)
    elif current_user.user_id == target_user.user_id:
        # PRAGMA - user is looking at their own folios
        return wrap_folios(current_user.folios())
    else:
        # PRAGMA - user is looking at someone else's folios
        visible_folios = target_user.folios_visible_to_user(current_user)
        if len(visible_folios) == 0:
            raise NOT_FOUND_ERROR
        return wrap_folios(visible_folios)
