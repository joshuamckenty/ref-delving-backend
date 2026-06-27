import json
from typing import List

import pytest
from api.models.comment import AboutEdge, Comment, UserEdge
from api.models.folio import Folio
from api.models.post import Post
from api.models.user import User


class TestCommentModel:
    def test_get_comments_for_post(self, session, basic_folio):

        post_one = basic_folio.post_objs[0]
        is_about = AboutEdge(session=session, object=post_one)
        comment_one = Comment(session=session, contents="""This post seems silly. Maybe add more numbers to it?""")
        comment_one.is_about = [is_about]
        comment_one.author = UserEdge(session=session, object=User.get_by(session, user_id=post_one.owner.user_id))
        comment_one.save()

        comment_two = Comment(session=session, is_about=[is_about], contents="""You're silly!""")
        comment_two.save()

        comments = Comment.get_all_by_rel(session, AboutEdge, post_one)
        assert comment_one.comment_id in [x.comment_id for x in comments]
        assert comment_two.comment_id in [x.comment_id for x in comments]

        fresh_comment = Comment.get_by(session, comment_id=comment_one.comment_id)
        json_string = json.dumps(comment_one.dict())
        assert json_string is not None
        assert fresh_comment.contents == comment_one.contents

    def test_authors_can_have_comments(self, session, comment_thread: List, default_delving_user: User):
        fetched_comments = Comment.get_all_by_rel(session, UserEdge, default_delving_user)
        fetched_comment_ids = [x.comment_id for x in fetched_comments]
        assert len(fetched_comments) > 0
        for comment in fetched_comments:
            assert comment.author.object.user_id == default_delving_user.user_id
        for comment in comment_thread:
            assert comment.comment_id in fetched_comment_ids

    def test_comments_can_be_about_folios_and_posts(self, comment_thread: List):
        for comment in comment_thread:
            about_types = [type(x.object).__name__ for x in comment.is_about]
            assert Folio.__name__ in about_types
            assert Post.__name__ in about_types
