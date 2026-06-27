from contextlib import contextmanager
from http import HTTPStatus
from typing import List, Optional

import deprecation
from fastapi import Depends, HTTPException, Security
from fastapi.security import HTTPAuthorizationCredentials, SecurityScopes
from fastapi_auth0 import Auth0
from sentry_sdk import set_user

from api.models import get_graph_client
from api.models.delta_record import (DELTA_NOT_FOUND_EXCEPTION_MESSAGE,
                                     DELTA_STATUS, DeltaGetOrCreateException,
                                     DeltaNotFoundException, DeltaRecord)
from api.models.folio import PERMISSIONS as FOLIO_PERMISSIONS
from api.models.folio import Folio
from api.models.post import Post, PostNotFoundException
from api.models.user import User
from engine.delta import Delta
from engine.delvewb import ENGINE_VERSION

from ..auth import (Auth0HTTPBearer, DelvingAuth0User, get_auth0_guest_sdk,
                    get_auth0_sdk)


def implicit_scheme(auth0_sdk: Auth0 = Depends(get_auth0_sdk)) -> Auth0HTTPBearer:
    return auth0_sdk.implicit_scheme


def get_db_session():
    graph = get_graph_client()
    with graph.driver.session() as session:
        yield session


def user_owns(user: User, posts: List[Post] = [], folios: List[Folio] = []):
    if not user:
        return False
    for post in posts:
        # JMC SLOW!
        post.load()
        if post.owner.user_id != user.user_id:
            return False
    for folio in folios:
        if folio.user_id != user.user_id:
            return False
    return True


def folio_contains(folio: Folio, post_ids: List[str] = [], posts: List[Post] = []):

    found_post_ids = [p.object.post_id for p in folio.posts_rels]

    if post_ids:
        return all([post_id in found_post_ids for post_id in post_ids])
    elif posts:
        return all([post.post_id in found_post_ids for post in posts])
    return False


@deprecation.deprecated(details="Shared folio slugs are not supported anymore")
def shared_folio(sharing_slug: Optional[str] = None, session=Depends(get_db_session)):
    """Validates that the requested folio, post, or delta is explicitly shared"""
    if not sharing_slug:
        return None
    return Folio.get_by(session, sharing_slug=sharing_slug)


async def get_auth0_user(security_scopes: SecurityScopes,
                         creds: Optional[HTTPAuthorizationCredentials] = Depends(Auth0HTTPBearer(auto_error=False)),
                         auth0_sdk=Security(get_auth0_sdk)):
    user = await auth0_sdk.get_user(security_scopes, creds)
    if user:
        set_user({"id": user.id})
    return user


async def get_guest_auth0_user(security_scopes: SecurityScopes,
                               creds: Optional[HTTPAuthorizationCredentials] = Depends(Auth0HTTPBearer(auto_error=False)),
                               auth0_sdk=Security(get_auth0_guest_sdk)):
    user = await auth0_sdk.get_user(security_scopes, creds)
    if user:
        set_user({"id": user.id})
    return user


def get_delving_user(
    auth0_user: DelvingAuth0User = Security(get_auth0_user, scopes=[]),
    session=Depends(get_db_session)
):
    return User.get_or_create_from_auth0_user(session, auth0_user)


def get_delving_guest_user(
    auth0_user: Optional[DelvingAuth0User] = Security(get_guest_auth0_user),
    session=Depends(get_db_session)
):
    if not auth0_user:
        return None
    return User.get_or_create_from_auth0_user(session, auth0_user)


def target_user(
        username: Optional[str] = None,
        email: Optional[str] = None,
        session=Depends(get_db_session)):
    if username:
        return User.get_by_username(session, username)
    elif email:
        return User.get_by_email(session, email)
    return None


def target_folio(
    folio_slug: Optional[str] = None,
    folio_id: Optional[str] = None,
    target_user: Optional[User] = Depends(target_user),
    user: Optional[User] = Depends(get_delving_guest_user),
    session=Depends(get_db_session)
):
    if folio_id:
        return Folio.get_by_id(session, folio_id)
    if target_user and folio_slug:
        return Folio.get_from_slug(session, folio_slug, target_user.user_id)
    if user and folio_slug:
        return Folio.get_from_slug(session, folio_slug, user.user_id)
    return None


def permitted_folio(
    target_folio: Folio = Depends(target_folio),
    auth0_user: Optional[DelvingAuth0User] = Security(get_guest_auth0_user),
    user: Optional[User] = Depends(get_delving_guest_user)
):
    if not target_folio:
        return None
    if auth0_user and auth0_user.permissions and "admin:super" in auth0_user.permissions:
        return target_folio
    if target_folio.marked_for_deletion is not None:
        return None
    if target_folio.public:
        return target_folio
    if user and target_folio.user_has_permission(user, FOLIO_PERMISSIONS.READ):
        return target_folio
    return None


def allowed_folio(
    folio: Optional[Folio] = Depends(permitted_folio),
):
    if folio is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="No folio found.")
    return folio


def allowed_post(
    post_id: str,
    user: Optional[User] = Depends(get_delving_guest_user),
    permitted_folio: Optional[Folio] = Depends(permitted_folio),
    session=Depends(get_db_session)
):
    try:
        post = Post.get_by(session, post_id=post_id)
    except PostNotFoundException:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="No post found.")
    if permitted_folio and folio_contains(permitted_folio, posts=[post]):
        return post
    if user and user_owns(user, posts=[post]):
        return post
    raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="No valid user or sharing token found.")


def allowed_delta(
    left_post_id: Optional[str] = None,
    right_post_id: Optional[str] = None,
    delta_id: Optional[str] = None,
    target_folio: Optional[Folio] = Depends(target_folio),
    # shared_folio: Optional[Folio] = Depends(shared_folio),
    auth0_user: Optional[DelvingAuth0User] = Security(get_guest_auth0_user),
    user: Optional[User] = Depends(get_delving_guest_user),
    session=Depends(get_db_session)
):
    if not left_post_id and not right_post_id and not delta_id:
        # TODO: We should be able to return a 400 here, but comments and other things depend on not throwing an error
        # raise HTTPException(HTTPStatus.BAD_REQUEST,
        #                     f"A delta_id or left/right post_ids are required, got delta_id: {delta_id}, l: {left_post_id}, r: {right_post_id}")
        return None

    delta_id = delta_id or f"{left_post_id}_{right_post_id}"
    if "_" not in delta_id:
        print(f"A delta_id should be in the format [left_post_id]_[right_post_id], got delta_id: {delta_id}")
        raise HTTPException(HTTPStatus.NOT_FOUND, DELTA_NOT_FOUND_EXCEPTION_MESSAGE)

    if not user and not target_folio:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Target workbook was empty or not found for requested delta_id {delta_id}")

    if not left_post_id or not right_post_id:
        left_post_id, right_post_id = delta_id.split("_")

    if target_folio:
        if auth0_user and auth0_user.permissions and "admin:super" in auth0_user.permissions:
            pass
        elif not folio_contains(target_folio, post_ids=[left_post_id, right_post_id]):
            raise HTTPException(HTTPStatus.NOT_FOUND, DELTA_NOT_FOUND_EXCEPTION_MESSAGE)
        elif user and not target_folio.user_has_permission(user, FOLIO_PERMISSIONS.READ):
            raise HTTPException(HTTPStatus.NOT_FOUND, DELTA_NOT_FOUND_EXCEPTION_MESSAGE)
        elif not user and not target_folio.public:
            raise HTTPException(HTTPStatus.NOT_FOUND, DELTA_NOT_FOUND_EXCEPTION_MESSAGE)
    elif not user:
        # FIXME: this is a security vulnerability, we should not allow direct access to deltas
        # # without checking to see whether they own the folio. This is a temporary fix.
        raise HTTPException(HTTPStatus.NOT_FOUND, DELTA_NOT_FOUND_EXCEPTION_MESSAGE)
    try:
        delta = DeltaRecord.get_or_create_by_post_ids(session, left_post_id, right_post_id)
    except PostNotFoundException:
        raise HTTPException(HTTPStatus.NOT_FOUND, DELTA_NOT_FOUND_EXCEPTION_MESSAGE)
    if not delta:
        raise HTTPException(HTTPStatus.NOT_FOUND, DELTA_NOT_FOUND_EXCEPTION_MESSAGE)
    return delta


def owned_folio(
    allowed_folio: Folio = Depends(allowed_folio),
    user: User = Depends(get_delving_guest_user),
):
    return user_owns(user, folios=[allowed_folio]) and allowed_folio or None


def owned_post(
    allowed_post: Post = Depends(allowed_post),
    user: User = Depends(get_delving_guest_user),
):
    return user_owns(user, posts=[allowed_post]) or None


def owned_account(account_id: str, user: User = Depends(get_delving_user)):
    accounts = user.get_accounts()
    for account in accounts:
        if account.account_id == account_id:
            return account
    raise Exception("User does not own this account or account not found")


class RequirePlanType:
    def __init__(self, plan_type: str):
        self.plan_type = plan_type

    def __call__(self, user: User = Depends(get_delving_user)):
        for membership in user.membership_rels:
            if membership.subject.plan_type == self.plan_type:
                return True
        return False
