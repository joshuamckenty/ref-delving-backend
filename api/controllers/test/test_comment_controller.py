from http import HTTPStatus
from typing import List
from api.models.comment import Comment, CommentThread
from api.models.delta_record import DeltaRecord
from api.models.edges import AboutEdge, UserEdge
from api.models.folio import Folio
from fastapi.testclient import TestClient


class TestCommentController:

    def test_get_comments_about_folio(self, session, basic_folio: Folio, comment_thread: List[Comment], default_user_session):
        params = {'folio_id': basic_folio.folio_id}
        resp = default_user_session["client"].get("/comments", params=params)
        assert resp.status_code == HTTPStatus.OK
        fetched_thread = resp.json()[0]
        for comment in comment_thread:
            assert comment.comment_id in [x["comment_id"] for x in fetched_thread["comments"]]
        for comment in fetched_thread["comments"]:
            assert comment["username"] is not None

    def test_get_comments_about_delta(self, session, basic_folio: Folio, comment_thread: List[Comment], default_user_session):
        delta = DeltaRecord.get_or_create_by_post_ids(session, basic_folio.posts[1].post_id, basic_folio.posts[0].post_id)
        params = {'delta_id': delta.delta_id}
        resp = default_user_session["client"].get("/comments", params=params)
        assert resp.status_code == HTTPStatus.OK
        fetched_thread = resp.json()[0]
        for comment in comment_thread:
            assert any([x["comment_id"] for x in fetched_thread["comments"]])
        for comment in fetched_thread["comments"]:
            assert comment["username"] is not None

    def test_comments_for_private_folios_not_found_for_unauth_whether_folio_exists_or_not(
            self, basic_folio: Folio, comment_thread: List[Comment], unauthorized_user_client: TestClient):

        status = HTTPStatus.NOT_FOUND

        params = {'folio_id': 'not_a_folio_id'}
        resp = unauthorized_user_client.get("/comments", params=params)
        assert resp.status_code == status

        params = {'folio_id': basic_folio.folio_id}
        resp = unauthorized_user_client.get("/comments", params=params)
        assert resp.status_code == status

    def test_comments_bad_request_raises(self, session, basic_folio: Folio, default_user_session):
        resp = default_user_session["client"].post("/comments", params={'bad_key': 'bad_value'})
        assert resp.status_code == HTTPStatus.BAD_REQUEST or resp.status_code == HTTPStatus.UNPROCESSABLE_ENTITY

    def test_comments_for_public_folios_can_be_fetched_by_unauthenticated_users(
            self, basic_folio: Folio, comment_thread: List[Comment], unauthorized_user_client: TestClient):

        params = {'folio_id': basic_folio.folio_id}
        resp = unauthorized_user_client.get("/comments", params=params)
        assert resp.status_code == HTTPStatus.NOT_FOUND

        basic_folio.public = True
        basic_folio.save()

        params = {'folio_id': basic_folio.folio_id}
        resp = unauthorized_user_client.get("/comments", params=params)
        assert resp.status_code == HTTPStatus.OK

        fetched_thread = resp.json()[0]
        for comment in comment_thread:
            assert comment.comment_id in [x["comment_id"] for x in fetched_thread["comments"]]
        for comment in fetched_thread["comments"]:
            assert comment["username"] is not None

        basic_folio.public = False
        basic_folio.save()

    def test_add_comment_to_folio(self, session, basic_folio: Folio, default_user_session):
        client: TestClient = default_user_session["client"]
        comment1 = Comment(session=session, contents="I think this folio is pretty.")
        comment2 = Comment(session=session, contents="I think this folio is VERY pretty.")
        params = {'folio_id': basic_folio.folio_id}
        resp = client.post("/comments", params=params, data=comment1.json())
        assert resp.status_code == HTTPStatus.OK

        resp = client.post("/comments", params=params, data=comment2.json())
        assert resp.status_code == HTTPStatus.OK

        resp = client.get("/comments", params=params)
        assert resp.status_code == HTTPStatus.OK

        fetched_thread = resp.json()[0]

        fresh_comments = fetched_thread["comments"]
        newest_comment = fresh_comments[-1]
        assert comment2.contents == newest_comment["contents"]

    def test_comment_can_be_deleted_by_author(self, session, basic_folio: Folio, default_delving_user, default_user_session):
        client: TestClient = default_user_session["client"]
        post_one = basic_folio.post_objs[0]
        is_about = AboutEdge(session=session, object=post_one)
        comment_one = Comment(session=session, contents="""Deletable comment""")
        comment_one.author = UserEdge(session=session, object=default_delving_user)
        comment_one.is_about = [is_about]
        comment_one.save()

        resp = client.delete("/comments", data=comment_one.json())
        assert resp.status_code == HTTPStatus.NO_CONTENT

        fresh_comment = Comment.get_by(session=session, comment_id=comment_one.comment_id)
        assert fresh_comment is None
        fresh_comment = Comment.get_by(session=session, comment_id=comment_one.comment_id, ignore_deleted=False)
        assert fresh_comment.marked_for_deletion is not None

    def test_comment_cannot_be_deleted_by_non_author(self, session, comment_thread: List[Comment], random_user_session):
        client: TestClient = random_user_session["client"]

        client.raise_server_exceptions = False
        resp = client.delete("/comments", data=comment_thread[0].json())

        assert resp.status_code == HTTPStatus.FORBIDDEN
        fresh_comment = Comment.get_by(session=session, comment_id=comment_thread[0].comment_id)
        assert fresh_comment.marked_for_deletion is None

    def test_comment_can_be_edited_by_author(self, session, comment_thread: List[Comment], default_user_session):
        client: TestClient = default_user_session["client"]
        new_contents = "I am overriding the contents now."

        updated_comment = comment_thread[0]
        updated_comment.contents = new_contents

        resp = client.patch("/comments", data=updated_comment.json())

        assert resp.status_code == HTTPStatus.OK
        fresh_comment = Comment.get_by(session=session, comment_id=updated_comment.comment_id)

        assert fresh_comment.contents == new_contents

    def test_comment_cannot_be_edit_by_non_author(self, session, comment_thread: List[Comment], random_user_session):
        client: TestClient = random_user_session["client"]
        new_contents = "Shouldn't be able to patch to this."
        comment = comment_thread[0]
        comment.contents = new_contents

        client.raise_server_exceptions = False
        resp = client.patch("/comments", data=comment.json())

        assert resp.status_code == HTTPStatus.FORBIDDEN
        fresh_comment = Comment.get_by(session=session, comment_id=comment.comment_id)
        assert fresh_comment.contents != new_contents
