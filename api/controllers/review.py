from http import HTTPStatus
from os import environ
from fastapi import HTTPException
from typing import List

from api.controllers.depends import (allowed_folio, allowed_post,
                                     get_db_session, get_delving_user, implicit_scheme)
from api.models.delta_record import DeltaRecord
from api.models.edges import LeftEdge, RightEdge
from api.models.folio import Folio, sort_date_added
from api.models.post import Post
from api.models.review import Review
from fastapi import APIRouter, BackgroundTasks, Body, Depends
from neo4j import Session

from api.models.user import User
from api.utils import heaptrack


router = APIRouter(dependencies=[Depends(implicit_scheme)], tags=["review"])
public_router = APIRouter(tags=["review"])


async def calculate_review(review):
    review.calculate()
    review.save()


def create_review(review_post, folio, session):
    common_ancestor_post_id = default_ancestor_id_for_post(folio, review_post)
    if review_post.ancestor_post_id and review_post.ancestor_post_id in [p.post_id for p in folio.posts]:
        common_ancestor_post_id = review_post.ancestor_post_id
    target_post = folio.posts[-1]

    owners_delta = DeltaRecord.get_or_create_by_post_ids(session, common_ancestor_post_id, target_post.post_id)
    owners_delta.maybe_attempt_computation()

    contrib_delta = DeltaRecord.get_or_create_by_post_ids(session, common_ancestor_post_id, review_post.post_id)
    contrib_delta.maybe_attempt_computation()

    review = Review(session=session, review_id=review_post.post_id, folio_id=folio.folio_id)
    review.left_delta_rel = LeftEdge(session=session, object=owners_delta)
    review.right_delta_rel = RightEdge(session=session, object=contrib_delta)
    review.save()
    # review.queue_calculation()
    return review


@public_router.get('/folio/{folio_id}/post/{post_id}/review')
def review_post(
        post_id: str,
        background_task: BackgroundTasks,
        session: Session = Depends(get_db_session),
        folio: Folio = Depends(allowed_folio)):

    review_post = None
    review = None

    for post in folio.posts:
        if post.post_id == post_id:
            review = Review.get_by_merged_post(session, post_id)[0]
            if review:
                return review.dict(exclude={'left_delta': {'changesets': True}, 'right_delta': {'changesets': True}})
            else:
                raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="No review associated with the post.")

    if not review_post:
        for post in folio.pending_posts:
            if post.post_id == post_id:
                review_post = post

    if review_post is None:
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail="Post not proposed post in folio.")

    review = Review.get_by(session, review_id=review_post.post_id)
    if not review:
        review = create_review(review_post, folio, session)
        # background_task.add_task(create_review, review_post, folio, session)
        # raise HTTPException(status_code=HTTPStatus.CONFLICT)

    if not review.changesets:
        if environ.get("QUEUES_AVAILABLE", "False") == "True":
            review.queue_calculation()
            raise HTTPException(status_code=HTTPStatus.CONFLICT)
        else:
            review.calculate()
    return review.dict(exclude={'left_delta': {'changesets': True}, 'right_delta': {'changesets': True}})


def default_ancestor_id_for_post(folio, proposed_post):
    posts = folio.posts
    posts.sort(key=sort_date_added, reverse=True)
    for post in posts:
        if float(post.date_added) < float(proposed_post.date_added):
            return post.post_id
    return folio.posts[0].post_id


@public_router.patch('/folio/{folio_id}/post/{post_id}/review')
async def modify_review(
        session: Session = Depends(get_db_session),
        post: Post = Depends(allowed_post),
        folio: Folio = Depends(allowed_folio),
        decisions: dict = Body(...)):
    review = Review.get_by(session, review_id=post.post_id)
    if not review:
        raise HTTPException(404, "Review has not been started yet.")
    review.add_decision(decisions)
    return review.dict(exclude={'left_delta': {'changesets': True}, 'right_delta': {'changesets': True}})


@public_router.delete('/folio/{folio_id}/post/{post_id}/review', status_code=204)
async def delete_decisions_from_review(
        session: Session = Depends(get_db_session),
        post: Post = Depends(allowed_post),
        folio: Folio = Depends(allowed_folio),
        decisions: List[dict] = Body(...)):
    review = Review.get_by(session, review_id=post.post_id)
    if not review:
        raise HTTPException(404)
    for decision in decisions:
        review.remove_decision(decision)
    return


@public_router.post('/folio/{folio_id}/post/{post_id}/review', status_code=200)
async def complete_review(
        session: Session = Depends(get_db_session),
        user: User = Depends(get_delving_user),
        post: Post = Depends(allowed_post),
        folio: Folio = Depends(allowed_folio)):
    review = Review.get_by(session, review_id=post.post_id)
    if not review:
        raise HTTPException(404)
    review.complete_review()
    user.complete_review(review)
    user.save()

    heaptrack("review-completed", user.email)
    return {'redirect_url': folio.url}


@public_router.get('/task/process-review')
async def process_review(review_id: str, session: Session = Depends(get_db_session)):
    review = Review.get_by(session, review_id=review_id)
    post = review.apply_review()


@public_router.get('/task/prepare-review')
async def prepare_review(review_id: str, session: Session = Depends(get_db_session)):
    review = Review.get_by(session, review_id=review_id)
    if not review:
        return  # queued attempt to calculate a review that doesn't exist?
    review.calculate()
