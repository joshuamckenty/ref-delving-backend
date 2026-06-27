import json
from http import HTTPStatus
from time import time

import pytest
from faker import Faker

from api.models.delta_record import DeltaRecord
from api.models.edges import LeftEdge, RightEdge
from api.models.folio import PERMISSIONS, Folio
from api.models.post import (POST_STATUS_ACCEPTED, POST_STATUS_ARCHIVED,
                             POST_STATUS_PENDING, Post)
from api.models.review import Review
from api.models.user import ROLES, User
from api.test.helpers import (create_post_from_delve_workbook,
                              force_add_collaborator, make_test_folio)


class TestFolioFetching:
    def test_returns_404_fetching_folio_by_slug_if_it_doesnt_exist(self, default_user_session):
        folio_slug = "single-cell-a-xlsx"
        default_user_session["client"].raise_server_exceptions = False
        folio_not_yet_created_resp = default_user_session["client"].get(
            f"/folio/{folio_slug}"
        )
        assert folio_not_yet_created_resp.status_code > 400

    def test_deleted_folio_returns_404(self, session, default_user_session, default_delving_user, single_cell_a):
        post = create_post_from_delve_workbook(session, single_cell_a, default_delving_user)
        folio = Folio.create_folio(session, default_delving_user, "Test Folio")
        folio.claim_post(post)
        folio.delete()

        response = default_user_session["client"].get(f"/folio/{folio.slug}")
        assert response.status_code == HTTPStatus.NOT_FOUND

    def test_fetching_folio_includes_owner_prop(self, default_delving_user, default_user_session, basic_folio, single_cell_a):
        response = default_user_session["client"].get(f"/folio/{basic_folio.slug}")
        assert response.status_code == 200
        folio = response.json()
        assert "owner" in folio

        response = default_user_session["client"].get(f"/folio/id/{basic_folio.folio_id}")
        assert response.status_code == 200
        folio = response.json()
        assert "owner" in folio

        response = default_user_session["client"].get(f"/{default_delving_user.username}/{basic_folio.slug}")
        assert response.status_code == 200
        folio = response.json()
        assert "owner" in folio

    def test_fetching_folio_contains_posts(self, default_delving_user, default_user_session, basic_folio, single_cell_a):

        def _verify_post_props(folio):
            assert len(folio['posts']) == 3
            found_filename = any([p for p in folio['posts'] if p['filename'] == single_cell_a.filename][0])
            assert found_filename
            assert (all(['date_added' in p for p in folio['posts']]))

        response = default_user_session["client"].get(f"/folio/{basic_folio.slug}")
        assert response.status_code == 200
        _verify_post_props(response.json())

        response = default_user_session["client"].get(f"/folio/id/{basic_folio.folio_id}")
        assert response.status_code == 200
        _verify_post_props(response.json())

        response = default_user_session["client"].get(f"/{default_delving_user.username}/{basic_folio.slug}")
        assert response.status_code == 200
        _verify_post_props(response.json())

    def test_fetching_folio_doesnt_return_pending_posts_for_anon_user(self, session, default_delving_user, unknown_user_session, collab_folio_with_pending_posts):
        collab_folio_with_pending_posts.public = True
        collab_folio_with_pending_posts.save()

        response = unknown_user_session["client"].get(f"/{default_delving_user.username}/{collab_folio_with_pending_posts.slug}")
        assert response.status_code == 200
        response_json = response.json()
        assert 'pending_posts' not in response_json

        collab_folio_with_pending_posts.public = False
        collab_folio_with_pending_posts.save()

    def test_user_has_all_permissions_on_own_folio(
        self, session, default_user_session, basic_folio
    ):
        username = User.get_by_email(session, default_user_session["email"]).username
        response = default_user_session["client"].get(f"/{username}/{basic_folio.slug}")
        folio_json = response.json()
        assert set(PERMISSIONS.ALL(str=True)) == set(folio_json["permissions"])

    def test_folio_includes_collaborators_for_users_with_read_group_permission(
            self, session, default_delving_user, default_user_session, random_user_session,
            unauthorized_user_client, collab_folio_with_pending_posts):

        response = default_user_session['client'].get(f"/folio/id/{collab_folio_with_pending_posts.folio_id}")
        resonse_json = response.json()
        assert 'collaborators' in resonse_json
        assert len(resonse_json['collaborators']) == 1

        response = default_user_session['client'].get(f"/{default_delving_user.username}/{collab_folio_with_pending_posts.slug}")
        resonse_json = response.json()
        assert 'collaborators' in resonse_json
        assert len(resonse_json['collaborators']) == 1

        response = random_user_session['client'].get(f"/{default_delving_user.username}/{collab_folio_with_pending_posts.slug}")
        resonse_json = response.json()
        assert 'collaborators' in resonse_json
        assert len(resonse_json['collaborators']) == 1

        collab_folio_with_pending_posts.public = True
        collab_folio_with_pending_posts.save()

        response = unauthorized_user_client.get(f"/{default_delving_user.username}/{collab_folio_with_pending_posts.slug}")
        assert response.status_code == HTTPStatus.OK
        resonse_json = response.json()
        assert 'collaborators' not in resonse_json

        collab_folio_with_pending_posts.public = False
        collab_folio_with_pending_posts.save()

    def test_folio_includes_role_for_current_user(
            self, basic_folio, default_delving_user, default_user_session, random_users_folio, unauthorized_user_client,
            collab_folio_with_pending_posts: Folio, random_user_session, random_delving_user):

        response = default_user_session['client'].get(f"/folio/id/{collab_folio_with_pending_posts.folio_id}")
        resonse_json = response.json()
        assert 'role' in resonse_json
        assert resonse_json['role'] == 'owner'

        response = default_user_session['client'].get(f"/{default_delving_user.username}/{collab_folio_with_pending_posts.slug}")
        resonse_json = response.json()
        assert 'role' in resonse_json
        assert resonse_json['role'] == 'owner'

        response = random_user_session['client'].get(f"/{default_delving_user.username}/{collab_folio_with_pending_posts.slug}")
        resonse_json = response.json()
        assert 'role' in resonse_json
        assert resonse_json['role'] == 'contributor'

        collab_folio_with_pending_posts.update_collaborator_role(random_delving_user, ROLES.REVIEWER)

        response = random_user_session['client'].get(f"/{default_delving_user.username}/{collab_folio_with_pending_posts.slug}")
        resonse_json = response.json()
        assert 'role' in resonse_json
        assert resonse_json['role'] == 'reviewer'

        random_users_folio.public = True
        random_users_folio.save()

        response = default_user_session["client"].get(f"/{random_delving_user.username}/{random_users_folio.slug}")
        folio = response.json()
        assert "role" in folio
        assert folio["role"] == 'none'

        response = unauthorized_user_client.get(f"/{random_delving_user.username}/{random_users_folio.slug}")
        folio = response.json()
        assert "role" in folio
        assert folio["role"] == 'none'

        # cleanup
        collab_folio_with_pending_posts.update_collaborator_role(random_delving_user, ROLES.CONTRIBUTOR)
        collab_folio_with_pending_posts.save()
        random_users_folio.public = False
        random_users_folio.save()

    def test_unauthenticated_user_can_see_folio_via_sharing_slug(
        self, unauthorized_user_client, basic_folio
    ):
        basic_folio.generate_sharing_slug()
        basic_folio.save()
        response = unauthorized_user_client.get(basic_folio.sharing_url)
        folio_json = response.json()
        assert "permissions" in folio_json
        assert set(folio_json["permissions"]) == {PERMISSIONS.READ.value}

    def test_other_delving_users_can_fetch_folio_via_sharing_slug(
        self, session, random_user_session, default_user_session, single_cell_a
    ):
        folio = make_test_folio(
            session,
            default_user_session["client"],
            single_cell_a.filename,
            single_cell_a.sheet_path,
        )
        folio.generate_sharing_slug()
        folio.save()
        result = random_user_session["client"].get(folio.sharing_url)
        assert result.status_code == 200
        assert "folio_id" in result.json()

    def test_fetch_folio_of_different_user_respects_public_bit(
        self, random_user_session, unauthorized_user_client, default_delving_user, basic_folio
    ):
        for client in [random_user_session["client"], unauthorized_user_client]:
            result = client.get(f"/{default_delving_user.username}/{basic_folio.slug}")
            assert result.status_code == 404

        basic_folio.public = True
        basic_folio.save()

        for client in [random_user_session["client"], unauthorized_user_client]:
            result = client.get(f"/{default_delving_user.username}/{basic_folio.slug}")
            assert result.status_code == 200
            folio = result.json()
            assert set(folio["permissions"]) == {PERMISSIONS.READ.value}

        basic_folio.public = False
        basic_folio.save()

    def test_user_can_get_details_for_folio_they_collaborator_with(
        self, basic_folio: Folio, default_delving_user, random_delving_user, random_user_session
    ):
        force_add_collaborator(basic_folio, random_delving_user, ROLES.CONTRIBUTOR)

        result = random_user_session["client"].get(f'/{default_delving_user.username}/{basic_folio.slug}')
        assert result.status_code == 200

        result = random_user_session["client"].get(f'/folio/id/{basic_folio.folio_id}')
        assert result.status_code == 200

        folio = result.json()
        assert set(folio["permissions"]) == set(p.value for p in Folio.permissions_for_role(ROLES.CONTRIBUTOR))

    def test_folio_posts_includes_status_property(self, basic_folio, default_user_session):
        response = default_user_session["client"].get(f"/folio/id/{basic_folio.folio_id}")
        posts = response.json()["posts"]
        for post in posts:
            assert "status" in post
            assert post["status"] == POST_STATUS_ACCEPTED

    def test_archived_post_dont_appear_on_returned_folio(self, session, default_user_session, collab_folio_with_pending_posts):
        folio_posts_count = len(collab_folio_with_pending_posts.posts)
        folio_pending_posts_count = len(collab_folio_with_pending_posts.pending_posts)

        pending_post: Post = collab_folio_with_pending_posts.pending_posts[0]
        left_post: Post = collab_folio_with_pending_posts.posts[0]
        owners_right_post: Post = collab_folio_with_pending_posts.posts[1]

        owners_delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, owners_right_post.post_id)
        owners_delta.calculate()

        contributor_delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, pending_post.post_id)
        contributor_delta.calculate()

        review = Review(session=session, folio_id=collab_folio_with_pending_posts.folio_id)
        review.left_delta_rel = LeftEdge(session=session, object=owners_delta)
        review.right_delta_rel = RightEdge(session=session, object=contributor_delta)
        review.calculate()
        review.save()
        review.apply_review()

        folio_response = default_user_session["client"].get(f"/folio/{collab_folio_with_pending_posts.slug}")
        assert folio_response.status_code == 200
        folio = folio_response.json()
        assert len(folio["posts"]) == folio_posts_count + 1
        assert len(folio["pending_posts"]) == folio_pending_posts_count - 1

    def test_post_comes_with_message(self, basic_folio, default_user_session):
        response = default_user_session['client'].get(f"/folio/id/{basic_folio.folio_id}")
        posts = response.json()["posts"]
        assert len(posts) > 0
        for post in posts:
            assert "message" in post

    def test_add_message_to_post(self, basic_folio, default_user_session):
        first_post = basic_folio.posts[0]
        response = default_user_session['client'].patch(
            f"/folio/{basic_folio.folio_id}/post/{first_post.post_id}/message", json={"message": "this is a simple message"})
        assert response.status_code == HTTPStatus.OK

        response = default_user_session['client'].get(f"/folio/id/{basic_folio.folio_id}")
        post = response.json()["posts"][0]
        assert "message" in post
        assert post["message"] == "this is a simple message"


@pytest.mark.parametrize(
    "url, username, method, response_code",
    [
        ("/folio/id/{basic_folio.folio_id}", "default", "get", 200),
        ("/folio/id/{basic_folio.folio_id}", "unauthorized", "get", 404)
    ],
)
def test_app_permissions(url, username, method, response_code, basic_folio,
                         default_user_session, random_user_session, unauthorized_user_client):
    clients = {"default": default_user_session["client"],
               "random": random_user_session["client"],
               "unauthorized": unauthorized_user_client}
    full_url = eval(f"f'{url}'")
    response = getattr(clients[username], method)(full_url)
    assert response.status_code == response_code


class TestFolioUploads:
    def test_put_call_to_folio_adds_a_post(
        self, session, random_user_session, single_cell_a, single_cell_b1
    ):
        folio = make_test_folio(
            session,
            random_user_session["client"],
            single_cell_a.filename,
            single_cell_a.sheet_path,
        )
        resp = random_user_session["client"].put(
            f"/folio/{folio.slug}",
            files={
                "files": (
                    single_cell_b1.filename,
                    open(single_cell_b1.sheet_path, "rb"),
                    "application/octet-stream",
                )
            },
        )
        assert resp.status_code == 200
        folio_dict = resp.json()["folio"]
        assert "posts" in folio_dict
        assert len(folio_dict["posts"]) == 2
        assert folio_dict["posts"][1]["filename"] == single_cell_b1.filename

    def test_upload_same_file_with_same_name_creates_new_folio(
        self, session, random_user_session, single_cell_a
    ):
        fake = Faker()
        random_file_name = fake.file_name(extension="xlsx")
        make_test_folio(
            session,
            random_user_session["client"], random_file_name, single_cell_a.sheet_path
        )
        second_folio = make_test_folio(
            session,
            random_user_session["client"], random_file_name, single_cell_a.sheet_path
        )
        assert second_folio.name.endswith("-1")

    def test_upload_different_file_with_same_name_creates_new_folio(
        self, session, random_user_session, single_cell_a, single_cell_b1
    ):
        Faker.seed(time())
        fake = Faker()
        random_file_name = fake.file_name(extension="xlsx")
        make_test_folio(
            session,
            random_user_session["client"], random_file_name, single_cell_a.sheet_path
        )
        second_folio = make_test_folio(
            session,
            random_user_session["client"], random_file_name, single_cell_b1.sheet_path
        )
        assert second_folio.name.endswith("-1")

    def test_put_call_with_many_files_adds_many_posts(
        self, session, random_user_session, single_cell_a, single_cell_b1, single_cell_b2
    ):
        folio = make_test_folio(
            session,
            random_user_session["client"],
            single_cell_a.filename,
            single_cell_a.sheet_path,
        )
        list_of_files_to_add = [single_cell_b1, single_cell_b2]
        files = [
            (
                "files",
                (x.filename, open(x.sheet_path, "rb"), "application/octet-stream"),
            )
            for x in list_of_files_to_add
        ]

        resp = random_user_session["client"].put(f"/folio/{folio.slug}", files=files)
        assert resp.status_code == 200
        folio_dict = resp.json()["folio"]
        assert "posts" in folio_dict
        assert len(folio_dict["posts"]) == 3
        assert folio_dict["posts"][2]["filename"] == single_cell_b2.filename
        assert folio_dict["posts"][1]["filename"] == single_cell_b1.filename
        assert folio_dict["posts"][0]["filename"] == single_cell_a.filename


class TestFolioMutations:
    def test_folio_can_be_renamed(
        self, session, basic_folio, default_user_session, single_cell_a
    ):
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
            folio_rename_response = default_user_session["client"].patch(
                f"/folio/{basic_folio.folio_id}", params={"new_name": new_name}
            )
            assert folio_rename_response.status_code == 200
            folio = json.loads(folio_rename_response.text)["folio"]
            assert folio["name"] == new_name

        second_folio = make_test_folio(
            session,
            default_user_session["client"],
            single_cell_a.filename,
            single_cell_a.sheet_path,
        )
        default_user_session["client"].raise_server_exceptions = False
        folio_rename_dupe_fail = default_user_session["client"].patch(
            f"/folio/{second_folio.folio_id}", params={"new_name": new_names[-1]}
        )
        assert folio_rename_dupe_fail.status_code == 409

        folio_rename_empty_fail = default_user_session["client"].patch(
            f"/folio/{second_folio.folio_id}", params={"new_name": ""}
        )
        assert folio_rename_empty_fail.status_code == 400

    def test_folio_reorder_changes_post_order(self, basic_folio, default_user_session):
        first_post = basic_folio.post_objs[0]
        reorder_resp = default_user_session["client"].post(
            f"/folio/{basic_folio.folio_id}/reorder?from_pos=1&to_pos=2"
        )
        assert reorder_resp.status_code == 200
        basic_folio.load()
        assert basic_folio.post_objs[1].post_id == first_post.post_id

    def test_folio_reorder_doesnt_change_post_order_on_pending_posts(self, collab_folio_with_pending_posts, default_user_session):
        first_pending_post = collab_folio_with_pending_posts.pending_posts[0]
        first_post = collab_folio_with_pending_posts.posts[0]
        reorder_resp = default_user_session["client"].post(
            f"/folio/{collab_folio_with_pending_posts.folio_id}/reorder?from_pos=1&to_pos=2"
        )
        assert reorder_resp.status_code == 200
        collab_folio_with_pending_posts.load()
        assert collab_folio_with_pending_posts.posts[1].post_id == first_post.post_id
        assert collab_folio_with_pending_posts.pending_posts[0].post_id == first_pending_post.post_id

    def test_folio_can_be_bulk_reoredered(self, basic_folio, default_user_session):

        orig_order = [post.post_id for post in basic_folio.post_objs]
        curr_post_ids = ",".join(orig_order)

        reorder_resp = default_user_session["client"].post(
            f"/folio/{basic_folio.folio_id}/reorder?post_ids={curr_post_ids}"
        )

        assert reorder_resp.status_code == 200
        basic_folio.load()

        new_order = [post.post_id for post in basic_folio.post_objs]
        assert new_order != orig_order.reverse()

    def test_folio_can_generate_sharing_slug(self, basic_folio, default_user_session):
        folio_generate_response = default_user_session["client"].patch(
            f"/folio/{basic_folio.folio_id}", params={"generate_sharing_slug": True}
        )

        assert folio_generate_response.status_code == 200
        folio = folio_generate_response.json()
        assert "sharing_url" in folio["folio"]

    def test_folio_can_toggle_public_visibility(self, basic_folio, default_user_session):
        folio_generate_response = default_user_session["client"].patch(
            f"/folio/{basic_folio.folio_id}", params={"public": True}
        )
        basic_folio.load()
        assert basic_folio.public is True

        folio_generate_response = default_user_session["client"].patch(
            f"/folio/{basic_folio.folio_id}", params={"public": False}
        )
        basic_folio.load()
        assert basic_folio.public is False

    def test_sample_folio_can_be_copied(self, basic_folio, default_user_session):
        folio_generate_response = default_user_session["client"].patch(
            f"/folio/{basic_folio.folio_id}", params={"public": True}
        )
        basic_folio.load()
        assert basic_folio.public is True

        folio_generate_response = default_user_session["client"].patch(
            f"/folio/{basic_folio.folio_id}", params={"public": False}
        )
        basic_folio.load()
        assert basic_folio.public is False


class TestFolioDeletions:

    def test_folio_can_be_removed(self, basic_folio, default_user_session):
        folio_remove_response = default_user_session["client"].delete(
            f"/folio/{basic_folio.folio_id}"
        )
        assert folio_remove_response.status_code == HTTPStatus.NO_CONTENT
        basic_folio.marked_for_deletion = None
        basic_folio.save()

    def test_deleting_folio_renames_slug(self, basic_folio, default_user_session):
        slug = basic_folio.slug
        folio_remove_response = default_user_session["client"].delete(
            f"/folio/{basic_folio.folio_id}"
        )
        assert folio_remove_response.status_code == HTTPStatus.NO_CONTENT
        basic_folio.load()
        assert basic_folio.slug != slug


class TestPostDeletions:

    def test_delete_post_from_folio(self, basic_folio, default_user_session):
        folio_id = basic_folio.folio_id
        assert len(basic_folio.posts) == 3
        third_post_id = basic_folio.post_objs[2].post_id
        post_remove_response = default_user_session["client"].delete(f"/folio/{folio_id}/post/{third_post_id}")
        assert post_remove_response.status_code == HTTPStatus.NO_CONTENT
        basic_folio.load()
        assert len(basic_folio.posts) == 2

        post_remove_response = default_user_session["client"].delete(f"/folio/{folio_id}/post/{third_post_id}")
        assert post_remove_response.status_code == HTTPStatus.NO_CONTENT

        basic_folio.remove_post(basic_folio.post_objs[1].post_id)
        assert len(basic_folio.posts) == 1

        last_post_id = basic_folio.post_objs[0].post_id
        last_post_remove_response = default_user_session["client"].delete(f"/folio/{folio_id}/post/{last_post_id}")

        assert last_post_remove_response.status_code == HTTPStatus.FORBIDDEN
        assert len(basic_folio.posts) == 1

    def test_delete_pending_post_from_folio(self, collab_folio_with_pending_posts, default_user_session):
        folio_id = collab_folio_with_pending_posts.folio_id
        assert len(collab_folio_with_pending_posts.pending_posts) == 2
        top_pending_post = collab_folio_with_pending_posts.post_objs[4].post_id
        post_remove_response = default_user_session["client"].delete(f"/folio/{folio_id}/post/{top_pending_post}")
        assert post_remove_response.status_code == HTTPStatus.NO_CONTENT
        collab_folio_with_pending_posts.load()
        assert len(collab_folio_with_pending_posts.pending_posts) == 1

        last_pending_post = collab_folio_with_pending_posts.post_objs[3].post_id
        last_post_remove_response = default_user_session["client"].delete(f"/folio/{folio_id}/post/{last_pending_post}")

        assert post_remove_response.status_code == HTTPStatus.NO_CONTENT
        collab_folio_with_pending_posts.load()
        assert len(collab_folio_with_pending_posts.pending_posts) == 0

        last_post_remove_response = default_user_session["client"].delete(f"/folio/{folio_id}/post/{last_pending_post}")

        assert last_post_remove_response.status_code == HTTPStatus.NOT_FOUND
        assert len(collab_folio_with_pending_posts.pending_posts) == 0


class TestCollaboratorPermissions:

    @pytest.fixture(autouse=True)
    def setup(self, paid_delving_user):
        pass  # PRAGMA: JMC - this makes the default session a paid one

    def test_collaborator_cant_remove_folio(self, basic_folio, random_delving_user, random_user_session):
        force_add_collaborator(basic_folio, random_delving_user, ROLES.CONTRIBUTOR)

        folio_remove_response = random_user_session["client"].delete(f"/folio/{basic_folio.folio_id}")
        assert folio_remove_response.status_code == HTTPStatus.FORBIDDEN

        basic_folio.remove_collaborator(random_delving_user)

    def test_collaborator_cant_delete_post_from_folio(
            self,
            random_delving_user,
            default_delving_user,
            random_user_session,
            default_user_session,
            basic_folio):
        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": random_delving_user.email,
            "role": ROLES.CONTRIBUTOR.value})
        assert invite_response.status_code == 200
        token = invite_response.json()["token"]

        accept_response = random_user_session["client"].patch(f"/accept/collaboration/{default_delving_user.username}/{basic_folio.slug}",
                                                              json={"token": token, "status": 'accepted'})
        assert accept_response.status_code == 200

        collaborators_response = random_user_session["client"].get(f"/folio/id/{basic_folio.folio_id}/collaborators")
        assert collaborators_response.status_code == 200

        folio_id = basic_folio.folio_id
        assert len(basic_folio.posts) == 3
        third_post_id = basic_folio.post_objs[2].post_id
        post_remove_response = random_user_session["client"].delete(f"/folio/{folio_id}/post/{third_post_id}")
        assert post_remove_response.status_code == HTTPStatus.FORBIDDEN
        basic_folio.load()
        assert len(basic_folio.posts) == 3


class TestFolioCollaboration:

    @pytest.fixture(autouse=True)
    def setup(self, paid_delving_user):
        pass  # PRAGMA: JMC - this makes the default session a paid one

    def test_get_folio_collaborators(self, default_user_session, fake_delving_user, basic_folio):
        response = default_user_session["client"].get(f"/folio/id/{basic_folio.folio_id}/collaborators")
        assert response.status_code == HTTPStatus.OK
        collaborators_dict = response.json()
        assert collaborators_dict["folio_id"] == basic_folio.folio_id
        assert len(collaborators_dict["collaborators"]) == 0

        response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": fake_delving_user.email,
            "role": 'contributor'})
        assert response.status_code == HTTPStatus.OK

        response = default_user_session["client"].get(f"/folio/id/{basic_folio.folio_id}/collaborators")
        assert response.status_code == HTTPStatus.OK
        collaborators_dict = response.json()
        assert collaborators_dict["folio_id"] == basic_folio.folio_id
        collaborators = collaborators_dict["collaborators"]
        assert len(collaborators) == 1
        assert collaborators[0] is not None
        assert collaborators[0]["email"] == fake_delving_user.email
        assert collaborators[0]["status"] == 'pending'
        assert collaborators[0]["role"] == 'contributor'
        assert collaborators[0]["invited_timestamp"] is not None

    def test_get_collaborators_with_status(self, default_user_session, collab_folio_with_pending_posts):
        response = default_user_session["client"].get(f"/folio/id/{collab_folio_with_pending_posts.folio_id}/collaborators", params={
            "status": 'accepted'})
        assert response.status_code == HTTPStatus.OK
        collaborators_dict = response.json()
        collaborators = collaborators_dict["collaborators"]
        curr_len = len(collaborators)
        assert curr_len >= 1

        response = default_user_session["client"].get(f"/folio/id/{collab_folio_with_pending_posts.folio_id}/collaborators", params={
            "status": 'pending'})
        assert response.status_code == HTTPStatus.OK
        collaborators_dict = response.json()
        collaborators = collaborators_dict["collaborators"]
        assert len(collaborators) == curr_len - 1

    def test_get_collaborator_by_email(self, default_user_session, collab_folio_with_pending_posts, random_delving_user):
        collaborator_response = default_user_session["client"].get(
            f"/folio/id/{collab_folio_with_pending_posts.folio_id}/collaborators/{random_delving_user.email}")
        assert collaborator_response.status_code == HTTPStatus.OK
        collaborators_dict = collaborator_response.json()
        assert collaborators_dict["folio_id"] == collab_folio_with_pending_posts.folio_id
        collaborator = collaborators_dict["collaborator"]
        assert collaborator["email"] == random_delving_user.email
        assert collaborator["role"] == 'contributor'
        assert collaborator["status"] == 'accepted'
        assert collaborator["invited_timestamp"] is not None

    def test_collaborator_role_can_be_changed(
        self, default_user_session, default_delving_user,
        collab_folio_with_pending_posts: Folio, random_delving_user
    ):

        collab_folio_with_pending_posts.update_collaborator_role(random_delving_user, role=ROLES.REVIEWER)

        assert collab_folio_with_pending_posts.user_is_collaborator(random_delving_user)
        assert collab_folio_with_pending_posts.user_id == default_delving_user.user_id
        response = default_user_session["client"].patch(
            f"/folio/id/{collab_folio_with_pending_posts.folio_id}/collaborators/{random_delving_user.email}",
            json={"role": "reviewer"}
        )
        assert response.status_code == HTTPStatus.OK
        collab_folio_with_pending_posts.load()
        assert collab_folio_with_pending_posts.user_is_collaborator(random_delving_user)
        assert collab_folio_with_pending_posts.user_id == default_delving_user.user_id
        assert collab_folio_with_pending_posts.get_collaborator(random_delving_user).role == ROLES.REVIEWER

    def test_collaborator_can_be_removed(
        self, default_user_session, default_delving_user,
        collab_folio_with_pending_posts: Folio, random_delving_user
    ):

        force_add_collaborator(collab_folio_with_pending_posts, random_delving_user, ROLES.CONTRIBUTOR)
        assert collab_folio_with_pending_posts.user_is_collaborator(random_delving_user)
        assert collab_folio_with_pending_posts.user_id == default_delving_user.user_id

        response = default_user_session["client"].delete(
            f"/folio/id/{collab_folio_with_pending_posts.folio_id}/collaborators/{random_delving_user.email}"
        )
        assert response.status_code == HTTPStatus.NO_CONTENT
        collab_folio_with_pending_posts.load()
        assert not collab_folio_with_pending_posts.user_is_collaborator(random_delving_user)

        force_add_collaborator(collab_folio_with_pending_posts, random_delving_user, ROLES.CONTRIBUTOR)
        collab_folio_with_pending_posts.load()

    def test_collaborator_can_remove_themselves(self, collab_folio_with_pending_posts: Folio, random_delving_user, random_user_session):

        response = random_user_session["client"].delete(
            f"/folio/id/{collab_folio_with_pending_posts.folio_id}/collaborators/{random_delving_user.email}"
        )
        assert response.status_code == HTTPStatus.NO_CONTENT
        collab_folio_with_pending_posts.load()
        assert not collab_folio_with_pending_posts.user_is_collaborator(random_delving_user)

        force_add_collaborator(collab_folio_with_pending_posts, random_delving_user, ROLES.CONTRIBUTOR)
        collab_folio_with_pending_posts.load()

    def test_collab_cannot_remove_others(self, collab_folio_with_pending_posts, unknown_user_session, unknown_delving_user, random_delving_user):
        force_add_collaborator(collab_folio_with_pending_posts, unknown_delving_user, ROLES.CONTRIBUTOR)
        response = unknown_user_session["client"].delete(
            f"/folio/id/{collab_folio_with_pending_posts.folio_id}/collaborators/{random_delving_user.email}"
        )
        assert response.status_code == HTTPStatus.BAD_REQUEST
        collab_folio_with_pending_posts.load()
        assert collab_folio_with_pending_posts.user_is_collaborator(random_delving_user)

        collab_folio_with_pending_posts.remove_collaborator(unknown_delving_user)

    def test_change_folio_post_status(
        self, default_user_session, default_delving_user,
        collab_folio_with_pending_posts: Folio, random_delving_user
    ):

        pending_post = collab_folio_with_pending_posts.pending_posts[0]
        num_of_posts = len(collab_folio_with_pending_posts.posts)
        num_of_pending_posts = len(collab_folio_with_pending_posts.pending_posts)
        assert num_of_pending_posts >= 1

        def set_status(status):
            response = default_user_session['client'].patch(
                f"/folio/{collab_folio_with_pending_posts.folio_id}/post/{pending_post.post_id}/status", json={"status": status})
            assert response.status_code == HTTPStatus.OK
            return response.json()

        def get_status():
            response = default_user_session["client"].get(f"/folio/{collab_folio_with_pending_posts.slug}")
            assert response.status_code == HTTPStatus.OK
            return response.json()

        tests = [
            (POST_STATUS_ARCHIVED,
             num_of_posts,
             num_of_pending_posts - 1),
            (POST_STATUS_ACCEPTED,
             num_of_posts + 1,
             num_of_pending_posts - 1),
            (POST_STATUS_PENDING,
             num_of_posts,
             num_of_pending_posts)
        ]

        for status, num_posts, num_pp in [t for t in tests]:
            set_status(status)
            folio = get_status()
            assert len(folio['posts']) == num_posts
            assert len(folio['pending_posts']) == num_pp

        response = default_user_session["client"].get(f"/folio/{collab_folio_with_pending_posts.slug}")
        folio = response.json()

        found_post = next((post for post in folio['posts'] if post['post_id'] == pending_post.post_id), None)
        found_post = found_post or next((post for post in folio['pending_posts'] if post['post_id'] == pending_post.post_id), None)
        assert found_post is not None
        assert len(found_post['audit_log']) >= 3
        assert found_post['audit_log'][0]['attribute'] == 'status'
        assert found_post['audit_log'][0]['value'] == POST_STATUS_ARCHIVED
        assert found_post['audit_log'][1]['attribute'] == 'status'
        assert found_post['audit_log'][1]['value'] == POST_STATUS_ACCEPTED
        assert found_post['audit_log'][2]['attribute'] == 'status'
        assert found_post['audit_log'][2]['value'] == POST_STATUS_PENDING
