import datetime
from datetime import timedelta
from email.policy import default

import pytest
from api.controllers.depends import get_db_session
from api.models.user import ROLES, User
from api.models.delta_record import DeltaRecord
from api.models.edges import LeftEdge, RightEdge
from api.models.collaborator import COLLABORATOR_STATUS, Collaborator
from api.models.folio import (PERMISSIONS,
                              EmailException, Folio,
                              sort_pos_to_int)
from api.models.post import (POST_STATUS_ACCEPTED, POST_STATUS_ARCHIVED,
                             POST_STATUS_PENDING, Post)
from api.models.review import Review
from api.test.helpers import create_post_from_delve_workbook, make_test_folio
from api.test.users import random_email
from engine.delvewb import DelveWorkbook
from slugify import slugify
from api.test.helpers import force_add_collaborator
from api.models.comment import AboutEdge, Comment, UserEdge


class TestFolioContract:

    def test_folio_dict_has_slug_and_url(self, basic_folio):
        assert "slug" in dict(basic_folio)
        assert basic_folio.url is not None

    def test_posts_rels_have_date_added_property(self, basic_folio):
        assert basic_folio.posts_rels[0].date_added is not None
        assert datetime.datetime.now() - datetime.datetime.fromtimestamp(
            float(basic_folio.posts_rels[0].date_added)) < timedelta(minutes=1)

    def test_dict_includes_owner_username(self, default_delving_user, basic_folio):
        assert basic_folio.owner_username == default_delving_user.username

    def test_name_is_first_filename_without_extension(self, basic_folio):
        assert basic_folio.name == "single_cell.a"

    def test_slug(self, basic_folio):
        assert basic_folio.slug == "single-cell-a"

    def test_url(self, default_delving_user, basic_folio):
        assert basic_folio.url == f"/{default_delving_user.username}/single-cell-a"

    def test_folio_can_be_renamed(session, basic_folio, default_user_session, single_cell_a):
        new_names = [
            "bills-big-emporium",
            "Bill's Big Emporium",
            "Carl's Favorite Folio",
            "folio-ends-with-dash-",
            "-folio-starts-with-dash",
            "folio_with_underscore",
            "A folio \\ with a backslash",
            "Folio with emoji 🤔",
        ]

        for new_name in new_names:
            basic_folio.rename(new_name)
            assert basic_folio.name == new_name


class TestFolioGetting:

    def test_get_folio_by_slug(self, session, default_delving_user, basic_folio):
        folio = Folio.get_from_slug(session,
                                    basic_folio.slug, default_delving_user.user_id)
        assert folio.folio_id == basic_folio.folio_id

    def test_get_folio_by_name(self, session, default_delving_user, basic_folio):
        folio = Folio.get_from_name(
            session, basic_folio.name, default_delving_user.user_id)
        assert folio.folio_id == basic_folio.folio_id

    def test_get_for_current_user_includes_owned_folios(self, session, default_delving_user, basic_folio):
        folios_list = Folio.get_for_current_user(session, current_user=default_delving_user)
        assert len(folios_list) == 1
        assert folios_list[0].user_id == default_delving_user.user_id

    def test_folios_get_for_current_user_includes_owned_and_folios_they_collaborate_on(
            self, session, default_delving_user, basic_folio, random_users_folio):

        random_users_folio.public = True
        force_add_collaborator(random_users_folio, default_delving_user, ROLES.CONTRIBUTOR)
        random_users_folio.save()

        folios_list = Folio.get_for_current_user(session, current_user=default_delving_user)
        assert len(folios_list) == 2

        assert basic_folio.folio_id in [f.folio_id for f in folios_list]
        assert random_users_folio.folio_id in [f.folio_id for f in folios_list]

        assert all([basic_folio.user_id == default_delving_user.user_id
                    for f in folios_list if basic_folio.folio_id == f.folio_id])
        assert all([random_users_folio.user_id == random_users_folio.user_id
                    for f in folios_list if random_users_folio.folio_id == f.folio_id])

        # cleanup
        random_users_folio.public = False
        random_users_folio.remove_collaborator(default_delving_user)
        random_users_folio.save()

    def test_get_for_target_user_returns_only_public_folios_if_no_current_user(
            self, session, default_delving_user, basic_folio):

        folios_list = Folio.get_for_target_user(session, target_user=default_delving_user, current_user=None)
        assert len(folios_list) == 0

        basic_folio.public = True
        basic_folio.save()

        folios_list = Folio.get_for_target_user(session, target_user=default_delving_user, current_user=None)
        assert len(folios_list) == 1

        basic_folio.public = False
        basic_folio.save()

    def test_get_for_target_user_returns_only_public_folios_if_not_collaborating_with_current_user(
            self, session, default_delving_user, basic_folio, collab_folio_with_pending_posts, unknown_delving_user):

        folios_list = Folio.get_for_target_user(
            session, target_user=default_delving_user,
            current_user=unknown_delving_user)

        assert len(folios_list) == 0

        basic_folio.public = True
        basic_folio.save()

        folios_list = Folio.get_for_target_user(
            session, target_user=default_delving_user,
            current_user=unknown_delving_user)
        assert len(folios_list) == 1

        basic_folio.public = False
        basic_folio.save()

    def test_get_folios_for_target_user_returns_visible_folios_for_current_user(
            self, session, basic_folio, default_delving_user,
            random_delving_user, collab_folio_with_pending_posts):

        def get_folios():
            return Folio.get_for_target_user(session,
                                             target_user=default_delving_user,
                                             current_user=random_delving_user)
        folios_list = get_folios()
        assert len(folios_list) == 1

        force_add_collaborator(basic_folio, random_delving_user, ROLES.CONTRIBUTOR)
        basic_folio.save()
        folios_list = get_folios()
        assert len(folios_list) == 2
        basic_folio.remove_collaborator(random_delving_user)
        basic_folio.save()

        folios_list = get_folios()
        assert len(folios_list) == 1

        collab_folio_with_pending_posts.public = True
        collab_folio_with_pending_posts.save()
        assert len(folios_list) == 1

        basic_folio.public = True
        basic_folio.save()
        folios_list = get_folios()
        assert len(folios_list) == 2

        collab_folio_with_pending_posts.public = False
        collab_folio_with_pending_posts.save()
        basic_folio.public = False
        basic_folio.save()

    def test_get_folios_for_target_user_does_not_return_folios_for_other_users(
            self, session, default_delving_user,
            random_delving_user, collab_folio_with_pending_posts):

        collab_folio_with_pending_posts.public = True
        collab_folio_with_pending_posts.save()

        default_viewing_random = Folio.get_for_target_user(session,
                                                           target_user=random_delving_user,
                                                           current_user=default_delving_user)

        assert all(folio.user_id == random_delving_user.user_id for folio in default_viewing_random)

        user3email = random_email()
        collab_folio_with_pending_posts.invite_collaborator_by_email(user3email, ROLES.CONTRIBUTOR)
        user3 = User.get_by_email(session, user3email)
        force_add_collaborator(collab_folio_with_pending_posts, user3, ROLES.REVIEWER)
        collab_folio_with_pending_posts.save()

        default_viewing_random = Folio.get_for_target_user(session,
                                                           target_user=random_delving_user,
                                                           current_user=default_delving_user)
        assert len(default_viewing_random) == 0

        random_viewing_default = Folio.get_for_target_user(session,
                                                           target_user=default_delving_user,
                                                           current_user=random_delving_user)
        assert len(random_viewing_default) == 1
        assert all(folio.user_id == default_delving_user.user_id for folio in default_viewing_random)

        three_viewing_default = Folio.get_for_target_user(session,
                                                          target_user=default_delving_user,
                                                          current_user=user3)
        assert len(three_viewing_default) == 1
        assert all(folio.user_id == default_delving_user.user_id for folio in default_viewing_random)

        three_viewing_random = Folio.get_for_target_user(session,
                                                         target_user=random_delving_user,
                                                         current_user=user3)
        assert len(three_viewing_random) == 0

        default_viewing_three = Folio.get_for_target_user(session,
                                                          target_user=user3,
                                                          current_user=default_delving_user)
        assert len(default_viewing_three) == 0

        random_viewing_three = Folio.get_for_target_user(session,
                                                         target_user=user3,
                                                         current_user=random_delving_user)
        assert len(random_viewing_three) == 0

        collab_folio_with_pending_posts.remove_collaborator(user3)
        collab_folio_with_pending_posts.save()


class TestFolioOrdering:

    def test_posts_ordered_by_upload_date(self, session, default_delving_user,
                                          basic_folio: Folio,
                                          single_cell_a: DelveWorkbook):

        post_ids = [x.post_id for x in basic_folio.posts]
        assert len(basic_folio.posts) > 1
        new_post = create_post_from_delve_workbook(
            session, single_cell_a, default_delving_user)
        basic_folio.claim_post(new_post)
        assert basic_folio.post_objs[0].post_id == post_ids[0]
        assert basic_folio.post_objs[-1].post_id == new_post.post_id

    def test_ensure_integer_sorting_of_posts(self, session, default_delving_user,
                                             basic_folio: Folio,
                                             single_cell_a: DelveWorkbook):

        for i in range(11):
            new_post = create_post_from_delve_workbook(session, single_cell_a, default_delving_user)
            basic_folio.claim_post(new_post)
        posts = basic_folio.posts
        assert int(posts[-1].pos) == len(posts)

    def test_posts_can_be_reordered(self, basic_folio: Folio):
        post_ids = [x.post_id for x in basic_folio.posts]
        basic_folio.move_post(2, 1)

        assert basic_folio.posts[0].post_id == post_ids[1]
        assert basic_folio.posts[1].post_id == post_ids[0]
        assert basic_folio.posts[2].post_id == post_ids[2]

        basic_folio.move_post(1, 2)
        assert basic_folio.posts[0].post_id == post_ids[0]
        assert basic_folio.posts[1].post_id == post_ids[1]
        assert basic_folio.posts[2].post_id == post_ids[2]

    def test_posts_can_be_bulk_reordered(self, basic_folio: Folio):
        post_ids = [x.post_id for x in basic_folio.posts]
        post_ids.reverse()
        basic_folio.reorder_posts(post_ids)

        for idx, post in enumerate(basic_folio.posts):
            assert post.post_id == post_ids[idx]

    def test_sort_pos_to_int(self, collab_folio_with_pending_posts: Folio):
        try:
            posts = [x.object for x in collab_folio_with_pending_posts.posts_rels]
            posts[0].__dict__['pos'] = None
            posts.sort(key=sort_pos_to_int)
        except Exception:
            pytest.fail("This test should not fail")

    def test_pending_posts_sorted_by_date(self, collab_folio_with_pending_posts: Folio):
        pending_posts = collab_folio_with_pending_posts.pending_posts
        prev_date = 0.0
        for post in pending_posts:
            assert float(post.date_added) > float(prev_date)
            prev_date = post.date_added


class TestFolioRenaming:

    def test_folio_rename(self, default_delving_user, basic_folio):

        assert basic_folio.name == "single_cell.a"
        folio_id = basic_folio.folio_id

        new_names = [
            "This is my wonderful folio.",
            "bills-big-emporium",
            "Bill's Big Emporium",
            "Carl's Favorite Folio",
            "folio-ends-with-dash-",
            "-folio-starts-with-dash",
            "folio_with_underscore",
            "A folio \\ with a backslash",
            "Folio with emoji 🤔",
            "I love emoji 😀"]

        for new_name in new_names:
            basic_folio.rename(new_name)
            # renamed_folio = Folio.get_by_id(folio_id)
            assert basic_folio.name == new_name
            assert basic_folio.slug == slugify(new_name)

    def test_folio_rename_to_different_name_same_slug(self, default_delving_user, basic_folio):
        old_name = basic_folio.name
        new_name = f"\'{old_name}'"
        basic_folio.rename(new_name)
        assert basic_folio.name == new_name

    def test_folio_name_created_unique_and_not_empty(self, session, default_delving_user, basic_folio, single_cell_a):
        first_folio_name = basic_folio.name

        second_folio = Folio.create_folio(
            session, default_delving_user, single_cell_a.filename)
        second_folio_name = second_folio.name

        assert first_folio_name != second_folio_name

        with pytest.raises(Exception):
            second_folio.rename(first_folio_name)
        with pytest.raises(Exception):
            second_folio.rename("")
        assert second_folio.name == second_folio_name

    def test_folio_can_be_renamed_to_previously_deleted_folio_name_reusing_slug(self, session, basic_folio, default_user_session, single_cell_a):
        deleted_folio_name = basic_folio.name
        deleted_folio_slug = basic_folio.slug
        basic_folio.delete()
        second_folio = make_test_folio(session, default_user_session["client"], single_cell_a.filename, single_cell_a.sheet_path)
        second_folio.rename(deleted_folio_name)
        second_folio.save()
        assert second_folio.name == deleted_folio_name
        assert second_folio.slug == deleted_folio_slug


class TestFolioDelete:

    def test_folio_can_be_removed(self, session, default_delving_user, basic_folio):
        folios_before = Folio.get_for_current_user(
            session, current_user=default_delving_user)
        initial_length = len(folios_before)
        assert initial_length > 0
        basic_folio.delete()
        assert datetime.datetime.fromisoformat(basic_folio.marked_for_deletion).strftime(
            "%Y-%m-%d") == datetime.datetime.now().strftime(
            "%Y-%m-%d")
        folios_after = Folio.get_for_current_user(
            session, current_user=default_delving_user)
        assert len(folios_after) == initial_length - 1

    def test_post_can_be_removed(self, basic_folio):
        post_ids = [x.post_id for x in basic_folio.posts]
        initial_posts_length = len(basic_folio.posts)

        basic_folio.remove_post(post_ids[0])
        assert len(basic_folio.posts) == initial_posts_length - 1
        assert post_ids[1] in [x.post_id for x in basic_folio.posts]

        assert basic_folio.remove_post(post_ids[0]) is False

    def test_last_post_cannot_be_removed(self, basic_folio):

        while len(basic_folio.posts) > 1:
            first_post_id = basic_folio.post_objs[0].post_id
            basic_folio.remove_post(first_post_id)

        with pytest.raises(Exception):
            basic_folio.remove_post(basic_folio.post_objs[0].post_id)

    def test_proposed_post_can_be_removed(self, collab_folio_with_pending_posts):

        post_ids = [x.post_id for x in collab_folio_with_pending_posts.pending_posts]
        initial_posts_length = len(collab_folio_with_pending_posts.pending_posts)

        collab_folio_with_pending_posts.remove_post(post_ids[0])
        assert len(collab_folio_with_pending_posts.pending_posts) == initial_posts_length - 1

        # TODO: do we need a separate method to remove the review as well? what happens to orphaned reviews?


class TestFolioSharing:

    def test_folio_has_settable_public_field(self, default_delving_user, basic_folio):
        assert basic_folio.public is False
        basic_folio.public = True
        basic_folio.save()
        assert basic_folio.public is True

    def test_folio_can_generate_sharing_slug(self, session, basic_folio: Folio):
        slug = basic_folio.generate_sharing_slug()
        basic_folio.save()
        assert slug in basic_folio.sharing_url

        reloaded_folio = Folio.get_by_id(session, basic_folio.folio_id)
        assert reloaded_folio.sharing_slug == slug

    def test_user_must_have_ownership_role_to_invite(self, basic_folio: Folio, random_delving_user):
        with pytest.raises(Exception):
            basic_folio.invite_collaborator_by_email(random_delving_user.email, random_delving_user)

    def test_invited_email_cant_be_empty(self, basic_folio: Folio):
        with pytest.raises(EmailException):
            basic_folio.invite_collaborator_by_email("", ROLES.CONTRIBUTOR)

    def test_invited_role_cant_be_empty(self, basic_folio: Folio):
        with pytest.raises(Exception):
            basic_folio.invite_collaborator_by_email("some@email.tld", None)
        with pytest.raises(Exception):
            basic_folio.invite_collaborator_by_email("some@email.tld", '')

    def test_invited_role_must_be_present_in_folio_available_roles(self, basic_folio: Folio):
        with pytest.raises(Exception):
            basic_folio.invite_collaborator_by_email("some@email.tld", "not_a_role")
        with pytest.raises(Exception):
            basic_folio.invite_collaborator_by_email("some@email.tld", "collaborator")

    def test_invite_collaborator(self, random_delving_user, basic_folio: Folio):
        invited_user = basic_folio.invite_collaborator_by_email(random_delving_user.email, ROLES.CONTRIBUTOR)
        assert invited_user.is_new is True

    def test_cant_invite_user_twice_to_folio(self, basic_folio: Folio):
        invited_email = random_email()
        collaborators_size = None
        basic_folio.invite_collaborator_by_email(invited_email, ROLES.CONTRIBUTOR)
        collaborators = basic_folio.get_collaborators(COLLABORATOR_STATUS.PENDING)
        collaborators_size = len(collaborators)

        assert len([c for c in collaborators if c.email == invited_email.lower()]) == 1

        # TODO: Add multiprocessing tests for this
        basic_folio.invite_collaborator_by_email(invited_email, ROLES.CONTRIBUTOR)
        basic_folio.invite_collaborator_by_email(invited_email, ROLES.CONTRIBUTOR)
        basic_folio.invite_collaborator_by_email(invited_email, ROLES.CONTRIBUTOR)

        collaborators = basic_folio.get_collaborators(COLLABORATOR_STATUS.PENDING)

        assert len([c for c in collaborators if c.email == invited_email.lower()]) == 1

    def test_cant_invite_owner_to_folio(self, basic_folio: Folio):
        with pytest.raises(Exception):
            basic_folio.invite_collaborator_by_email(basic_folio.owner.email, ROLES.CONTRIBUTOR)
        with pytest.raises(Exception):
            force_add_collaborator(basic_folio, basic_folio.owner, ROLES.CONTRIBUTOR)

    def test_folio_get_pending_collaborators(self, default_delving_user, random_delving_user, basic_folio: Folio):
        basic_folio.invite_collaborator_by_email(random_delving_user.email, ROLES.CONTRIBUTOR)

        collaborators = basic_folio.get_collaborators(COLLABORATOR_STATUS.PENDING)
        assert len(collaborators) > 0
        collaborator = [c for c in collaborators if c.email == random_delving_user.email][0]
        assert collaborator is not None
        assert collaborator.status == COLLABORATOR_STATUS.PENDING
        assert collaborator.invited_by == default_delving_user.user_id
        assert collaborator.invited_timestamp is not None

    def test_update_collaborator_status(self, random_delving_user, basic_folio: Folio):
        basic_folio.invite_collaborator_by_email(random_delving_user.email, ROLES.CONTRIBUTOR)
        basic_folio.update_collaborator_status(random_delving_user, status=COLLABORATOR_STATUS.ACCEPTED)

        collaborators = basic_folio.get_collaborators()
        collaborator = [invite for invite in collaborators if invite.email == random_delving_user.email][0]
        assert collaborator is not None
        assert collaborator.status == COLLABORATOR_STATUS.ACCEPTED
        assert collaborator.acknowledged_timestamp is not None

        basic_folio.update_collaborator_status(random_delving_user, status=COLLABORATOR_STATUS.DECLINED)

        collaborators = basic_folio.get_collaborators()
        collaborator = [c for c in collaborators if c.email == random_delving_user.email][0]
        assert collaborator is not None
        assert collaborator.status == COLLABORATOR_STATUS.DECLINED
        assert collaborator.acknowledged_timestamp is not None

        basic_folio.remove_collaborator(random_delving_user)

    def test_update_collaborator_role(self, random_delving_user, basic_folio: Folio):

        force_add_collaborator(basic_folio, random_delving_user, ROLES.CONTRIBUTOR)
        basic_folio.update_collaborator_role(random_delving_user, role=ROLES.REVIEWER)

        collaborators = basic_folio.get_collaborators()
        collaborator = [invite for invite in collaborators if invite.email == random_delving_user.email][0]
        assert collaborator is not None
        assert collaborator.role == ROLES.REVIEWER

        basic_folio.remove_collaborator(random_delving_user)

    def test_remove_collaborators(self, random_delving_user, basic_folio: Folio):

        for c in basic_folio.collaborators:
            basic_folio.remove_collaborator(c)
        assert len(basic_folio.get_collaborators()) == 0

        force_add_collaborator(basic_folio, random_delving_user, ROLES.CONTRIBUTOR)
        assert len(basic_folio.get_collaborators()) == 1

        basic_folio.remove_collaborator(random_delving_user)
        basic_folio.save()

        assert len(basic_folio.collaborators) == 0
        assert len(basic_folio.get_collaborators()) == 0

    def test_collaborator_cached_collaborators_gets_refreshed(self, random_delving_user, basic_folio: Folio):

        for c in basic_folio.collaborators:
            basic_folio.remove_collaborator(c)
        assert len(basic_folio.get_collaborators()) == 0

        force_add_collaborator(basic_folio, random_delving_user, ROLES.CONTRIBUTOR)
        assert len(basic_folio.collaborators) == 1
        assert len(basic_folio.get_collaborators()) == 1
        assert basic_folio.user_is_collaborator(random_delving_user) is True

        basic_folio.remove_collaborator(random_delving_user)
        assert len(basic_folio.collaborators) == 0
        assert len(basic_folio.get_collaborators()) == 0
        assert basic_folio.user_is_collaborator(random_delving_user) is False

    def test_collaborator_contributors_have_correct_permissions(self, basic_folio: Folio, random_delving_user):
        force_add_collaborator(basic_folio, random_delving_user, ROLES.CONTRIBUTOR)
        assert set(basic_folio.permissions_for_user(random_delving_user)) == set(Folio.permissions_for_role(ROLES.CONTRIBUTOR))
        basic_folio.remove_collaborator(random_delving_user)

    def test_collaborator_reviewers_have_correct_permissions(self, basic_folio: Folio, random_delving_user):
        force_add_collaborator(basic_folio, random_delving_user, ROLES.REVIEWER)
        assert set(basic_folio.permissions_for_user(random_delving_user)) == set(Folio.permissions_for_role(ROLES.REVIEWER))
        basic_folio.remove_collaborator(random_delving_user)

    def test_folio_posts_only_shows_accepted(self, collab_folio_with_pending_posts):
        assert len(collab_folio_with_pending_posts.posts) == 3
        prev_post = None
        for post in collab_folio_with_pending_posts.posts:
            assert post.status == POST_STATUS_ACCEPTED
            if prev_post is not None:
                assert int(post.pos) == int(prev_post.pos) + 1
            prev_post = post

    def test_folio_pending_posts_only_shows_pending(self, collab_folio_with_pending_posts):
        assert len(collab_folio_with_pending_posts.pending_posts) == 2
        for post in collab_folio_with_pending_posts.pending_posts:
            assert post.pos is None
            assert post.status == POST_STATUS_PENDING


def test_merged_post_is_archived(session, collab_folio_with_pending_posts):
    folio_posts_count = len(collab_folio_with_pending_posts.posts)
    # create a pending post
    pending_post = collab_folio_with_pending_posts.pending_posts[0]
    left_post = collab_folio_with_pending_posts.posts[0]
    owners_right_post = collab_folio_with_pending_posts.posts[1]

    # create delta
    owners_delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, owners_right_post.post_id)
    owners_delta.calculate()
    contributor_delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, pending_post.post_id)
    contributor_delta.calculate()

    # create and apply review
    review = Review(session=session, folio_id=collab_folio_with_pending_posts.folio_id)
    review.left_delta_rel = LeftEdge(session=session, object=owners_delta)
    review.right_delta_rel = RightEdge(session=session, object=contributor_delta)
    review.calculate()
    review.save()
    review.apply_review()
    collab_folio_with_pending_posts.load()

    assert len(collab_folio_with_pending_posts.posts) == folio_posts_count + 1
    folio_posts_rels = collab_folio_with_pending_posts.posts_rels
    for rel in folio_posts_rels:
        if rel.object.post_id == pending_post.post_id:
            assert rel.status == POST_STATUS_ARCHIVED


class TestFolioPostEdge:

    def test_user_can_add_message_to_post(self, basic_folio: Folio):
        post = basic_folio.posts[0]
        basic_folio.add_message_to_post(post, "Simple Message")
        basic_folio.load()

        post = basic_folio.posts[0]
        assert post.message == "Simple Message"

    def test_update_post_status(self, collab_folio_with_pending_posts: Folio):
        pending_post = next((p for p in collab_folio_with_pending_posts.posts_rels if p.status == POST_STATUS_PENDING), None)
        assert pending_post is not None
        pending_post = pending_post.object
        collab_folio_with_pending_posts.update_post_status(pending_post, "archived")
        collab_folio_with_pending_posts.load()
        found_folio_post_edge = next(
            (p for p in collab_folio_with_pending_posts.posts_rels if p.object.post_id == pending_post.post_id), None)
        assert found_folio_post_edge.status == "archived"

        collab_folio_with_pending_posts.update_post_status(pending_post, "pending")
        collab_folio_with_pending_posts.load()
        found_folio_post_edge = next(
            (p for p in collab_folio_with_pending_posts.posts_rels if p.object.post_id == pending_post.post_id), None)
        assert found_folio_post_edge.status == "pending"

        collab_folio_with_pending_posts.update_post_status(pending_post, "accepted")
        collab_folio_with_pending_posts.load()
        found_folio_post_edge = next(
            (p for p in collab_folio_with_pending_posts.posts_rels if p.object.post_id == pending_post.post_id), None)
        assert found_folio_post_edge.status == "accepted"
        assert found_folio_post_edge.pos == "4"
        positions = [p.pos for p in collab_folio_with_pending_posts.posts_rels if p.pos is not None]
        assert len(positions) == len(set(positions))

        collab_folio_with_pending_posts.update_post_status(pending_post, "pending")
        collab_folio_with_pending_posts.load()
        found_folio_post_edge = next(
            (p for p in collab_folio_with_pending_posts.posts_rels if p.object.post_id == pending_post.post_id), None)
        assert found_folio_post_edge.status == "pending"
        assert found_folio_post_edge.pos is None


class TestCopyFolio:

    def test_folio_can_be_copied_from_another_user(self, session, random_delving_user, basic_folio):
        basic_folio.name = "Foo"
        # add a comment on the basic folio.
        is_about = AboutEdge(session=session, object=basic_folio)
        comment_string = """This post seems silly. Maybe add more numbers to it?"""
        comment_one = Comment(session=session, contents=comment_string)
        comment_one.is_about = [is_about]
        comment_one.author = UserEdge(session=session, object=User.get_by(session, user_id=basic_folio.user_id))
        comment_one.save()

        folio_copy = Folio.create_folio_from_folio(session, basic_folio, random_delving_user)

        # the folio has the same properties as the original folio
        assert folio_copy.name == "Foo"
        assert folio_copy.owner_username == random_delving_user.username

        # the posts are copied and attached to the folio.
        assert len(folio_copy.posts) == 3
        assert folio_copy.posts[0].filename == basic_folio.posts[0].filename

        # missing test that co
        comments = Comment.get_all_by_rel(session, AboutEdge, folio_copy)
        assert comments[0].contents == comment_string
