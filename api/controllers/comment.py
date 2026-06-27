import datetime
from http import HTTPStatus
from os import environ
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi_cache.decorator import cache

from api.comms import send_new_comment_email
from api.controllers.depends import (allowed_delta, allowed_folio,
                                     get_db_session, get_delving_guest_user,
                                     get_delving_user, implicit_scheme,
                                     permitted_folio)
from api.models import PERMISSIONS
from api.models.collaborator import COLLABORATOR_STATUS
from api.models.comment import Comment
from api.models.edges import AboutEdge, UserEdge
from api.models.folio import Folio, sort_date_added
from api.models.user import User
from api.utils import heaptrack
from engine.delta import Delta

router = APIRouter(dependencies=[Depends(implicit_scheme)], tags=["comment"])
public_router = APIRouter(tags=["comment"])


async def get_comments(
    user: User = Depends(get_delving_guest_user),
    permitted_folio: Optional[Folio] = Depends(permitted_folio),
    allowed_delta: Optional[Delta] = Depends(allowed_delta),
    session=Depends(get_db_session)
):
    if not allowed_delta and not permitted_folio:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND)
    threads = []
    if permitted_folio:
        comments = sorted(Comment.get_all_by_rel(session, AboutEdge, permitted_folio), key=lambda x: x.date_added)
        threads.append({"folio_id": permitted_folio.folio_id,
                        "comments": comments})
    if allowed_delta:
        comments = sorted(Comment.get_all_by_rel(session, AboutEdge, allowed_delta.right_post), key=lambda x: x.date_added)
        threads.append({"delta_id": allowed_delta.delta_id,
                        "comments": comments})
    for thread in threads:
        for comment in thread["comments"]:
            if user and comment.author.object.user_id == user.user_id:
                comment.permissions = {PERMISSIONS.READ, PERMISSIONS.DELETE, PERMISSIONS.EDIT}
            else:
                comment.permissions = {PERMISSIONS.READ}
    return threads


@public_router.get("/comments")
@cache(expire=5)
def get_comments(
        comments: Optional[List[List[Comment]]] = Depends(get_comments)):
    return comments


@router.delete("/comments", status_code=204)
def delete_comment(
        target_comment: Comment,
        user: User = Depends(get_delving_user),
        session=Depends(get_db_session)
):
    comment = Comment.get_by(session, comment_id=target_comment.comment_id)
    if not comment:
        raise HTTPException(status_code=404)
    if comment.author.object.user_id != user.user_id:
        raise HTTPException(status_code=403)
    comment.marked_for_deletion = datetime.datetime.now().isoformat()
    comment.save()


@router.post("/comments")
async def add_comment(
        comment: Comment,
        background_tasks: BackgroundTasks,
        permitted_folio: Optional[Folio] = Depends(permitted_folio),
        permitted_delta: Optional[Delta] = Depends(allowed_delta),
        user: User = Depends(get_delving_user),
        session=Depends(get_db_session)):
    comment._session = session
    comment.author = UserEdge(session=session, object=user)
    is_about = []
    if permitted_delta:
        is_about.append(AboutEdge(session=session, object=permitted_delta.right_post))
    elif permitted_folio:
        is_about.append(AboutEdge(session=session, object=permitted_folio))
    comment.is_about = is_about
    comment.save()

    heaptrack("comment-added", user.email)

    recipients = [x.email for x in permitted_folio.get_collaborators(
        status=COLLABORATOR_STATUS.ACCEPTED)]
    recipients.append(permitted_folio.owner_rel.subject.email)
    if user.email in recipients:
        recipients.remove(user.email)
    background_tasks.add_task(send_new_comment_email,
                              comment.author.object.name,
                              permitted_folio.name,
                              comment.date_added,
                              comment.contents,
                              F"{environ['APP_BASE_URL']}{permitted_folio.url}",
                              F"{environ['APP_BASE_URL']}/settings/profile",
                              recipients)
    return {}


@router.patch("/comments")
def patch_comment(
        patched_comment: Comment,
        user: User = Depends(get_delving_user),
        session=Depends(get_db_session)
):
    comment = Comment.get_by(session, comment_id=patched_comment.comment_id)
    if comment.author.object.user_id != user.user_id:
        raise HTTPException(status_code=HTTPStatus.FORBIDDEN)
    comment.contents = patched_comment.contents
    comment.save()
