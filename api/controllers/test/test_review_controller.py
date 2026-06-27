# from http import HTTPStatus
# from os import environ

# import pytest
# from api.controllers.review import default_ancestor_id_for_post
# from api.models.post import POST_STATUS_PENDING
# from api.models.user import ROLES
# from api.models.delta_record import DeltaRecord
# from api.models.folio import Folio
# from api.models.review import REVIEW_STATUS_ACCEPTED, REVIEW_STATUS_REJECTED, Review
# from api.test.helpers import create_post_from_delve_workbook, force_add_collaborator


# # This fixture must be included in any test that requires a ready review
# @pytest.fixture(scope='class')
# def real_review(session, default_user_session, collab_folio_with_pending_posts):
#     old_skip = environ.get("SKIP_CALCS", False)
#     del environ["SKIP_CALCS"]

#     contributed_post = collab_folio_with_pending_posts.pending_posts[0]
#     folio_id = collab_folio_with_pending_posts.folio_id
#     # contributor_delta = DeltaRecord.get_or_create_by_post_ids(
#     #     session, collab_folio_with_pending_posts.posts[1].post_id, contributed_post.post_id)
#     default_user_session["client"].raise_server_exceptions = False
#     review_resp = default_user_session["client"].get(F"/folio/{folio_id}/post/{contributed_post.post_id}/review")
#     assert review_resp.status_code == HTTPStatus.OK
#     review = Review.get_by(session, review_id=contributed_post.post_id)
#     yield review

#     if old_skip:
#         environ["SKIP_CALCS"] = old_skip


# class TestReviews:

#     def test_review_respects_folio_permissions(
#         self, default_user_session, random_user_session, real_review,
#         collab_folio_with_pending_posts: Folio, random_delving_user, unauthorized_user_client
#     ):
#         contributed_post = collab_folio_with_pending_posts.pending_posts[0]
#         folio_id = collab_folio_with_pending_posts.folio_id
#         assert collab_folio_with_pending_posts.public is False

#         response = default_user_session["client"].get(F"/folio/{folio_id}/post/{contributed_post.post_id}/review")
#         assert response.status_code == HTTPStatus.OK

#         response = unauthorized_user_client.get(F"/folio/{folio_id}/post/{contributed_post.post_id}/review")
#         assert response.status_code == HTTPStatus.NOT_FOUND

#         collab_folio_with_pending_posts.public = True
#         collab_folio_with_pending_posts.save()
#         response = unauthorized_user_client.get(F"/folio/{folio_id}/post/{contributed_post.post_id}/review")
#         assert response.status_code == HTTPStatus.OK
#         collab_folio_with_pending_posts.public = False

#         collab_folio_with_pending_posts.remove_collaborator(random_delving_user)
#         collab_folio_with_pending_posts.save()

#         response = random_user_session['client'].get(F"/folio/{folio_id}/post/{contributed_post.post_id}/review")
#         assert response.status_code == HTTPStatus.NOT_FOUND

#         force_add_collaborator(collab_folio_with_pending_posts, random_delving_user, ROLES.CONTRIBUTOR)
#         collab_folio_with_pending_posts.save()

#     def test_review_proposed_post_creates_review(self, session, default_user_session, collab_folio_with_pending_posts, real_review):
#         contributed_post = collab_folio_with_pending_posts.pending_posts[0]
#         folio_id = collab_folio_with_pending_posts.folio_id
#         contributor_delta = DeltaRecord.get_or_create_by_post_ids(
#             session, collab_folio_with_pending_posts.posts[1].post_id, contributed_post.post_id)
#         default_user_session["client"].raise_server_exceptions = False
#         review_resp = default_user_session["client"].get(F"/folio/{folio_id}/post/{contributed_post.post_id}/review")
#         assert review_resp.status_code == HTTPStatus.OK
#         review = review_resp.json()
#         assert review["right_delta"]["delta_id"] == contributor_delta.delta_id
#         assert "changesets" in review

#     def test_review_can_save_decisions(self, session, default_user_session, collab_folio_with_pending_posts, real_review):
#         decisions = {'Sheet1': {'changes': {'cell://D3': {'right': {'key': 'cell://D3', 'target': 'Sheet1'},
#                                                           'final': {'key': 'cell://D3', 'target': 'Sheet1'},
#                                                           'status': 'ACCEPTED'}}}}
#         contributed_post = collab_folio_with_pending_posts.pending_posts[0]
#         folio_id = collab_folio_with_pending_posts.folio_id
#         create_review_resp = default_user_session["client"].get(
#             F"/folio/{folio_id}/post/{contributed_post.post_id}/review")
#         review_resp = default_user_session["client"].patch(
#             F"/folio/{folio_id}/post/{contributed_post.post_id}/review",
#             json=decisions)
#         assert review_resp.status_code == HTTPStatus.OK
#         review = review_resp.json()
#         assert review["changesets"]["Sheet1"]["changes"]['cell://D3']["final"] == {'key': 'cell://D3', 'target': 'Sheet1'}

#     def test_review_returns_right_post_owner_picture(self, session, default_user_session, collab_folio_with_pending_posts):
#         contributed_post = collab_folio_with_pending_posts.pending_posts[0]
#         folio_id = collab_folio_with_pending_posts.folio_id
#         review_resp = default_user_session["client"].get(F"/folio/{folio_id}/post/{contributed_post.post_id}/review")
#         assert review_resp.status_code == HTTPStatus.OK
#         review = review_resp.json()
#         assert review["right_delta"]["right_post"]["owner_picture"] == contributed_post.owner_picture

#     def test_review_with_working_ancestor_post(self, default_user_session, collab_folio_with_pending_posts):
#         source_post = collab_folio_with_pending_posts.pending_posts[0]
#         target_post = collab_folio_with_pending_posts.posts[-1]
#         ancestor_post_id = source_post.ancestor_post_id
#         review_resp = default_user_session["client"].get(
#             F"/folio/{collab_folio_with_pending_posts.folio_id}/post/{source_post.post_id}/review")
#         assert review_resp.status_code == HTTPStatus.OK
#         review = review_resp.json()

#         assert review["left_delta"]["left_post"]["post_id"] == ancestor_post_id
#         assert review["right_delta"]["left_post"]["post_id"] == ancestor_post_id
#         assert review["left_delta"]["right_post"]["post_id"] == target_post.post_id
#         assert review["right_delta"]["right_post"]["post_id"] == source_post.post_id

#     def test_review_with_ancestor_post_id_that_doesnt_exist_uses_default(
#         self, session, default_user_session, collab_folio_with_pending_posts, real_review
#     ):
#         contributed_post = collab_folio_with_pending_posts.pending_posts[1]
#         target_post = collab_folio_with_pending_posts.posts[-1]

#         assert Review.get_by(session, review_id=contributed_post.post_id) is None

#         common_ancestor_post_id = default_ancestor_id_for_post(collab_folio_with_pending_posts, contributed_post)

#         original_ancestor_id = contributed_post.ancestor_post_id

#         contributed_post.ancestor_post_id = "post_id_that_doesnt_exist"
#         contributed_post.save()

#         default_user_session["client"].raise_server_exceptions = False
#         review_resp = default_user_session["client"].get(
#             F"/folio/{collab_folio_with_pending_posts.folio_id}/post/{contributed_post.post_id}/review")
#         assert review_resp.status_code == HTTPStatus.OK

#         review = Review.get_by(session, review_id=contributed_post.post_id)

#         assert review.left_delta.left_post.post_id == common_ancestor_post_id
#         assert review.right_delta.left_post.post_id == common_ancestor_post_id
#         assert review.left_delta.right_post.post_id == target_post.post_id
#         assert review.right_delta.right_post.post_id == contributed_post.post_id

#         contributed_post.ancestor_post_id = original_ancestor_id
#         contributed_post.save()

#     def test_default_ancestor_id_for_post(self, collab_folio_with_pending_posts):
#         """if we don't have an ancestor id on the post, find the last accepted post before the contributed post was uploaded"""
#         contributed_post = collab_folio_with_pending_posts.pending_posts[0]
#         contributed_post.ancestor_post_id = None

#         assert float(contributed_post.date_added) > float(collab_folio_with_pending_posts.posts[1].date_added)
#         assert float(contributed_post.date_added) < float(collab_folio_with_pending_posts.posts[2].date_added)

#         assert default_ancestor_id_for_post(collab_folio_with_pending_posts,
#                                             contributed_post) == collab_folio_with_pending_posts.posts[1].post_id

# # WIP: pending wb level conflicts. Deprecated due to replacing cell level changes on sheet level changes with context cells intead
#     # def test_review_post_returns_all_sheets_with_contents(self, session, collab_folio_with_pending_multisheet_posts, default_delving_user, random_delving_user, default_user_session, review_multisheet_a, review_multisheet_b1, review_multisheet_b2):
#     #     common_ancestor = create_post_from_delve_workbook(session, review_multisheet_a, default_delving_user)
#     #     folio = Folio.create_folio(session, default_delving_user, common_ancestor, review_multisheet_a.filename)

#     #     force_add_collaborator(folio, random_delving_user, ROLES.CONTRIBUTOR)

#     #     owners_update = create_post_from_delve_workbook(session, review_multisheet_b1, default_delving_user)
#     #     owners_update.ancestor_post_id = common_ancestor.post_id
#     #     owners_update.save()
#     #     folio.claim_post(owners_update)

#     #     owners_delta = DeltaRecord.get_or_create_by_post_ids(session, common_ancestor.post_id, owners_update.post_id)
#     #     owners_delta.calculate()

#     #     contributors_update = create_post_from_delve_workbook(session, review_multisheet_b2, random_delving_user)
#     #     contributors_update.ancestor_post_id = common_ancestor.post_id
#     #     contributors_update.save()
#     #     folio.claim_post(contributors_update, status=POST_STATUS_PENDING)

#     #     contributor_delta = DeltaRecord.get_or_create_by_post_ids(session, common_ancestor.post_id, contributors_update.post_id)
#     #     contributor_delta.calculate()

#     #     review_resp = default_user_session["client"].get(F"/folio/{folio.folio_id}/post/{contributors_update.post_id}/review")
#     #     review = review_resp.json()
#     #     added_sheet_changeset = review["changesets"]["Renamed Other Stuff"]
#     #     assert len(added_sheet_changeset["changes"]) == 3
#     #     assert added_sheet_changeset["changes"]['cell://B3']['right']['action'] == 'added'
#     #     assert added_sheet_changeset["changes"]['cell://B3']['right']['new_value'].replace("%20", " ") == 'This is my base'


# def test_get_review_by_merged_post_id_returns_review(default_user_session, simple_review, collab_folio_with_pending_posts):
#     pending_post = collab_folio_with_pending_posts.pending_posts[0]

#     simple_review.apply_review()
#     collab_folio_with_pending_posts.load()

#     merged_post = collab_folio_with_pending_posts.posts[3]

#     review_resp = default_user_session["client"].get(F"/folio/{collab_folio_with_pending_posts.folio_id}/post/{merged_post.post_id}/review")
#     assert review_resp.status_code == HTTPStatus.OK
#     review = review_resp.json()
#     assert review["folio_id"] == collab_folio_with_pending_posts.folio_id

#     proposed_post = review["right_delta"]["right_post"]
#     assert proposed_post["username"] == pending_post.username
#     assert proposed_post["filename"] == pending_post.filename


# def test_complete_review_sets_approver_and_date(default_user_session, simple_review, collab_folio_with_pending_posts, default_delving_user):
#     pending_post = collab_folio_with_pending_posts.pending_posts[0]
#     for target, changeset in simple_review.changesets.items():
#         for key, change in changeset["changes"].items():
#             change["status"] = REVIEW_STATUS_ACCEPTED if "right" in change else REVIEW_STATUS_REJECTED

#     simple_review.save()
#     review_resp = default_user_session["client"].post(
#         F"/folio/{collab_folio_with_pending_posts.folio_id}/post/{pending_post.post_id}/review")
#     assert review_resp.status_code == HTTPStatus.OK
#     simple_review.load()

#     assert simple_review.approver["username"] == default_delving_user.username
#     assert simple_review.date_completed
