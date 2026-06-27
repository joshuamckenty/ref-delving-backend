from os import environ
import pytest
from fastapi.testclient import TestClient
from api.models.comment import Comment
from api.models.delta_record import DeltaRecord
from api.models.edges import AboutEdge, LeftEdge, RightEdge, UserEdge
from api.models.folio import Folio
from api.models.review import Review
from api.models.user import ROLES
from api.models.post import POST_STATUS_PENDING
from api.test.helpers import create_post_from_delve_workbook, force_add_collaborator


@pytest.fixture(scope="function")
def real_calc():
    previous_val = environ.get("SKIP_CALCS")
    environ.pop("SKIP_CALCS")
    yield
    if previous_val:
        environ["SKIP_CALCS"] = previous_val

@pytest.fixture(scope="class")
def basic_folio(session, default_delving_user, single_cell_a, single_cell_b1) -> Folio:
    workbook_order = [single_cell_a, single_cell_b1, single_cell_a]
    folio = Folio.create_folio(
        session, default_delving_user, workbook_order[0].filename)
    for workbook in workbook_order:
        post = create_post_from_delve_workbook(session, workbook, default_delving_user)
        folio.claim_post(post)        
    yield folio


@pytest.fixture(scope="class")
def random_users_folio(session, random_delving_user, swap_row_a, swap_row_a_b1) -> Folio:
    workbook_order = [swap_row_a, swap_row_a_b1]
    folio = Folio.create_folio(session, random_delving_user, workbook_order[0].filename)
    for workbook in workbook_order:
        post = create_post_from_delve_workbook(session, workbook, random_delving_user)
        folio.claim_post(post)       
    yield folio


@pytest.fixture
def comment_thread(session, basic_folio, default_delving_user):
    comments = []
    silly_string = "This comment is boring."
    for post in basic_folio.post_objs:
        comment = Comment(session=session, contents=silly_string,
                          is_about=[
                              AboutEdge(session=session, object=post),
                              AboutEdge(session=session, object=basic_folio)
                          ],
                          author=UserEdge(session=session, object=default_delving_user))
        comment.save()
        comments.append(comment)
    return comments


@pytest.fixture(scope="class")
def collab_folio_with_pending_posts(session, review_a, review_b1, review_b2, review_b3, default_delving_user, random_delving_user):

    workbook_order = [review_b1, review_a, review_b1]
    first_post = create_post_from_delve_workbook(session, workbook_order[0], default_delving_user)

    folio = Folio.create_folio(session, default_delving_user, workbook_order[0].filename)
    folio.claim_post(first_post)

    force_add_collaborator(folio, random_delving_user, ROLES.CONTRIBUTOR)

    second_post = create_post_from_delve_workbook(session, workbook_order[1], default_delving_user)
    folio.claim_post(second_post)

    pending_post_1 = create_post_from_delve_workbook(session, review_b2, random_delving_user)
    pending_post_1.ancestor_post_id = second_post.post_id
    pending_post_1.save()
    folio.claim_post(pending_post_1, status=POST_STATUS_PENDING)

    third_post = create_post_from_delve_workbook(session, workbook_order[2], default_delving_user)
    third_post.ancestor_post_id = second_post.post_id
    third_post.save()
    folio.claim_post(third_post)

    pending_post_2 = create_post_from_delve_workbook(session, review_b3, random_delving_user)
    pending_post_2.ancestor_post_id = second_post.post_id
    pending_post_2.save()
    folio.claim_post(pending_post_2, status=POST_STATUS_PENDING)
    yield folio


@pytest.fixture(scope="class")
def collab_folio_with_pending_multisheet_posts(
    session, review_multisheet_a, review_multisheet_b1, review_multisheet_b2,
    review_multisheet_b3, default_delving_user, random_delving_user
):
    workbook_order = [review_multisheet_a, review_multisheet_b1, review_multisheet_b2, review_multisheet_b3]
    first_post = create_post_from_delve_workbook(session, workbook_order[0], default_delving_user)
    folio = Folio.create_folio(session, default_delving_user, workbook_order[0].filename)
    folio.claim_post(first_post)
    
    force_add_collaborator(folio, random_delving_user, ROLES.CONTRIBUTOR)

    second_post = create_post_from_delve_workbook(session, workbook_order[1], default_delving_user)
    second_post.ancestor_post_id = first_post.post_id
    second_post.save()
    folio.claim_post(second_post)
    third_post = create_post_from_delve_workbook(session, workbook_order[2], default_delving_user)
    third_post.ancestor_post_id = second_post.post_id
    third_post.save()
    folio.claim_post(third_post)

    pending_post_1 = create_post_from_delve_workbook(session, workbook_order[3], random_delving_user)
    pending_post_1.ancestor_post_id = second_post.post_id
    pending_post_1.save()
    folio.claim_post(pending_post_1, status=POST_STATUS_PENDING)
    yield folio


@pytest.fixture(scope="function")
def simple_review(session, collab_folio_with_pending_posts):
    left_post = collab_folio_with_pending_posts.posts[1]
    owners_right_post = collab_folio_with_pending_posts.posts[2]
    owners_delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, owners_right_post.post_id)
    owners_delta.calculate()

    contributed_right_post = collab_folio_with_pending_posts.pending_posts[0]
    contributor_delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, contributed_right_post.post_id)
    contributor_delta.calculate()

    review = Review(session=session, review_id=contributed_right_post.post_id, folio_id=collab_folio_with_pending_posts.folio_id)
    review.left_delta_rel = LeftEdge(session=session, object=owners_delta)
    review.right_delta_rel = RightEdge(session=session, object=contributor_delta)
    review.calculate()
    review.save()
    yield review