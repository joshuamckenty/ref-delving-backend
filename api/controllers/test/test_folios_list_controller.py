from http import HTTPStatus
from random import random
from typing import Dict, List
from api.models import PERMISSIONS
from api.test.helpers import force_add_collaborator
from api.models.user import ROLES
from api.models.user import User
from api.models.folio import Folio


def verify_permissions_for_folios(
    folios: List[Dict],
    current_user: User,
    role_when_collaborating: ROLES = None,
    third_party_owner: User = None,
):
    assert all("permissions" in f for f in folios)

    if current_user is None:
        assert all(set(f["permissions"]) == {PERMISSIONS.READ.value} for f in folios if f['public'])
        assert all(set(f["permissions"]) == {} for f in folios if not f['public'])
    else:
        for folio in folios:
            if folio["owner"] == current_user.user_id:
                assert set(PERMISSIONS.ALL(str=True)) == set(folio["permissions"])
            elif folio["owner"] == third_party_owner.user_id:
                assert set([p.value for p in Folio.permissions_for_role(role_when_collaborating)]) == set(folio["permissions"])
            else:
                raise PermissionError("Found a folio in this list that didn't have an expected relationship to current user")


class TestHomepageFoliosList:

    class TestPendingInvites:
        def test_folios_pending_invitations_have_read_permissions(self, default_user_session, default_delving_user, random_delving_user, random_user_session, basic_folio: Folio):
            basic_folio.invite_collaborator_by_email(random_delving_user.email, ROLES.CONTRIBUTOR)

            assert random_delving_user.email == random_user_session["email"]
            result = random_user_session["client"].get(f'/pending_folio_invites')
            assert result.status_code == HTTPStatus.OK
            folios = result.json()["folios"]
            assert len(folios) == 1
            for folio in folios:
                assert "permissions" in folio
                assert set(folio["permissions"]) == {PERMISSIONS.READ.value}

    class TestUnauthenticatedUsers:

        def test_unauthenticated_user_receives_404_if_target_user_has_no_public_folios(
            self, unauthorized_user_client, default_delving_user, basic_folio
        ):
            assert(basic_folio.public is False)
            result = unauthorized_user_client.get(f"/{default_delving_user.username}")
            assert result.status_code == HTTPStatus.NOT_FOUND

        def test_returns_404_if_target_user_does_not_exist(self, unauthorized_user_client):
            non_existent_folio_resp = unauthorized_user_client.get(
                "/non-existent-username-mbkvkywptw-ahzshjcdmc/not-a-folio"
            )
            assert non_existent_folio_resp.status_code == HTTPStatus.NOT_FOUND

        def test_unauthenticated_user_can_only_see_public_folios(
            self, unauthorized_user_client, basic_folio, collab_folio_with_pending_posts, default_delving_user
        ):
            basic_folio.public = True
            basic_folio.save()

            result = unauthorized_user_client.get(f"/{default_delving_user.username}")
            assert result.status_code == HTTPStatus.OK
            folios = result.json()["folios"]
            assert len(folios) == 1
            verify_permissions_for_folios(folios, None, None, third_party_owner=default_delving_user)

            basic_folio.public = False
            basic_folio.save()

            collab_folio_with_pending_posts.public = True
            collab_folio_with_pending_posts.save()

            result = unauthorized_user_client.get(f"/{default_delving_user.username}")
            assert result.status_code == HTTPStatus.OK
            folios = result.json()["folios"]
            assert len(folios) == 1
            verify_permissions_for_folios(folios, None, None, third_party_owner=default_delving_user)

            collab_folio_with_pending_posts.public = False
            collab_folio_with_pending_posts.save()

    class TestAuthenticatedUsersViewingTheirOwnFolios:
        def test_folios_list_can_be_empty(
            self, default_user_session, default_delving_user
        ):
            assert len(default_delving_user.folios()) == 0

            result = default_user_session["client"].get(f'/{default_delving_user.username}')
            assert result.status_code == HTTPStatus.OK
            assert result.json()["folios"] == []

        def test_user_sees_folios_they_own(
            self, default_user_session, default_delving_user, basic_folio
        ):
            result = default_user_session["client"].get(f'/{default_delving_user.username}')
            assert result.status_code == HTTPStatus.OK
            folios = result.json()["folios"]
            assert len(folios) == 1
            verify_permissions_for_folios(folios, current_user=default_delving_user)

        def test_user_sees_folios_they_collaborate_on(
            self, random_delving_user,
            collab_folio_with_pending_posts: Folio,
            random_user_session,
            default_delving_user
        ):

            assert random_delving_user.user_id in [c.user_id for c in collab_folio_with_pending_posts.collaborators]
            result = random_user_session["client"].get(f'/{random_delving_user.username}')
            assert result.status_code == HTTPStatus.OK
            folios = result.json()["folios"]
            assert len(folios) == 1
            verify_permissions_for_folios(folios,
                                          current_user=random_delving_user,
                                          role_when_collaborating=ROLES.CONTRIBUTOR,
                                          third_party_owner=default_delving_user)

        def test_user_can_see_their_own_folios_and_folios_they_collaborate_on_together(
            self, random_delving_user,
            collab_folio_with_pending_posts,
            random_user_session,
            random_users_folio,
            default_delving_user
        ):
            result = random_user_session["client"].get(f'/{random_delving_user.username}')
            assert result.status_code == HTTPStatus.OK
            folios = result.json()["folios"]
            assert len(folios) == 2
            verify_permissions_for_folios(folios,
                                          current_user=random_delving_user,
                                          role_when_collaborating=ROLES.CONTRIBUTOR,
                                          third_party_owner=default_delving_user)

        def test_owned_and_collab_folios_insenstive_to_public_bit(
            self, random_users_folio, collab_folio_with_pending_posts,
            default_delving_user, random_user_session, random_delving_user
        ):

            random_users_folio.public = True
            random_users_folio.save()
            result = random_user_session["client"].get(f'/{random_delving_user.username}')
            assert result.status_code == HTTPStatus.OK
            folios = result.json()["folios"]
            assert len(folios) == 2
            verify_permissions_for_folios(folios,
                                          current_user=random_delving_user,
                                          role_when_collaborating=ROLES.CONTRIBUTOR,
                                          third_party_owner=default_delving_user)

            collab_folio_with_pending_posts.public = True
            collab_folio_with_pending_posts.save()
            result = random_user_session["client"].get(f'/{random_delving_user.username}')
            assert result.status_code == HTTPStatus.OK
            folios = result.json()["folios"]
            assert len(folios) == 2
            verify_permissions_for_folios(folios,
                                          current_user=random_delving_user,
                                          role_when_collaborating=ROLES.CONTRIBUTOR,
                                          third_party_owner=default_delving_user)

            random_users_folio.public = False
            random_users_folio.save()
            result = random_user_session["client"].get(f'/{random_delving_user.username}')
            assert result.status_code == HTTPStatus.OK
            folios = result.json()["folios"]
            assert len(folios) == 2
            verify_permissions_for_folios(folios,
                                          current_user=random_delving_user,
                                          role_when_collaborating=ROLES.CONTRIBUTOR,
                                          third_party_owner=default_delving_user)

    class TestAuthenticatedUsersViewingAnothersFolios:

        def test_returns_404_if_target_user_does_not_exist(self, default_user_session):
            non_existent_folio_resp = default_user_session["client"].get(
                "/non-existent-username-mbkvkywptw-ahzshjcdmc/not-a-folio"
            )
            assert non_existent_folio_resp.status_code == HTTPStatus.NOT_FOUND

        def test_returns_404_if_target_user_has_no_public_folios_and_none_shared_with_current_user(
            self, random_user_session, default_delving_user
        ):
            result = random_user_session['client'].get(f"/{default_delving_user.username}")
            assert result.status_code == HTTPStatus.NOT_FOUND

        def test_returns_public_folios_and_folios_shared_with_current_user_owned_by_target(
            self, random_user_session, random_delving_user,
            random_users_folio: Folio,
            default_delving_user, default_user_session,
            basic_folio: Folio, collab_folio_with_pending_posts: Folio
        ):

            target = default_delving_user
            current_user_client = random_user_session["client"]

            result = current_user_client.get(f"/{target.username}")
            assert result.status_code == HTTPStatus.OK
            response = result.json()
            folios = response["folios"]
            assert len(folios) == 1

            basic_folio.public = True
            basic_folio.save()

            result = current_user_client.get(f"/{default_delving_user.username}")
            assert result.status_code == HTTPStatus.OK

            folios = result.json()["folios"]
            assert len(folios) == 2

            assert {folios[0]["folio_id"], folios[1]["folio_id"]} == {basic_folio.folio_id, collab_folio_with_pending_posts.folio_id}

            for folio in folios:
                assert "permissions" in folio
                if folio["folio_id"] == basic_folio.folio_id:
                    assert set(folio["permissions"]) == set([PERMISSIONS.READ.value])
                if folio["folio_id"] == collab_folio_with_pending_posts.folio_id:
                    assert set([p.value for p in Folio.permissions_for_role(ROLES.CONTRIBUTOR)]) == set(folio["permissions"])

            # cleanup
            basic_folio.public = False
            basic_folio.save()

        def test_unknown_folios_shared_with_target_user_do_not_appear_for_current_user(
            self, random_delving_user, random_user_session,
            default_delving_user, default_user_session,
            random_users_folio: Folio, collab_folio_with_pending_posts: Folio,
            basic_folio: Folio
        ):
            basic_folio.public = True
            basic_folio.save()
            collab_folio_with_pending_posts.public = True
            collab_folio_with_pending_posts.save()

            random_users_folio.public = True
            random_users_folio.save()

            assert random_delving_user.user_id in [c.user_id for c in collab_folio_with_pending_posts.collaborators]

            results = default_user_session["client"].get(f"/{random_delving_user.username}")
            folios = results.json()["folios"]
            assert len(folios) == 1
            assert folios[0]["folio_id"] == random_users_folio.folio_id

            collab_folio_with_pending_posts.public = False
            collab_folio_with_pending_posts.save()
            random_users_folio.public = False
            random_users_folio.save()
            basic_folio.public = False
            basic_folio.save()

        def test_folio_owners_dont_see_their_folio_on_anothers_homepage(
            self, random_delving_user, random_user_session,
            default_delving_user, default_user_session,
            collab_folio_with_pending_posts,
            random_users_folio: Folio
        ):

            # setup and verify
            owner = random_delving_user
            owner_user_client = random_user_session["client"]
            owners_folio = random_users_folio
            collaborator = default_delving_user
            collaborators_folio = collab_folio_with_pending_posts  # owned by default_user

            # collab_folio_with_pending_posts was used in prior tests,
            # so random user is a collaborator we need to ensure they
            # only have one folio for this test.
            collaborators_folio.remove_collaborator(owner)

            result = owner_user_client.get(f"/{owner.username}")
            assert result.status_code == HTTPStatus.OK
            assert len(result.json()["folios"]) == 1

            result = owner_user_client.get(f"/{collaborator.username}")
            assert result.status_code == HTTPStatus.NOT_FOUND

            # owner invites collaborator and gets their folios
            force_add_collaborator(owners_folio, collaborator, ROLES.CONTRIBUTOR)
            owners_folio.save()

            result = owner_user_client.get(f"/{collaborator.username}")
            assert result.status_code == HTTPStatus.NOT_FOUND

            # teardown
            owners_folio.remove_collaborator(collaborator)
            force_add_collaborator(collaborators_folio, owner, ROLES.CONTRIBUTOR)

    class TestFoliosListStructure:

        def test_folio_includes_collaborators_for_users_with_read_group_permission(
                self, session, default_delving_user, default_user_session, random_user_session,
                unauthorized_user_client, collab_folio_with_pending_posts):

            response = default_user_session['client'].get(f"/{default_delving_user.username}")
            folios = response.json()['folios']
            assert all(['collaborators' in f for f in folios])
            assert all([len(f['collaborators']) == 1 for f in folios])

            response = random_user_session['client'].get(f"/{default_delving_user.username}")
            folios = response.json()['folios']
            assert all(['collaborators' in f for f in folios])
            assert all([len(f['collaborators']) == 1 for f in folios])

            collab_folio_with_pending_posts.public = True
            collab_folio_with_pending_posts.save()

            response = unauthorized_user_client.get(f"/{default_delving_user.username}")
            assert response.status_code == HTTPStatus.OK
            folios = response.json()['folios']
            assert all(['collaborators' not in f for f in folios])

            collab_folio_with_pending_posts.public = False
            collab_folio_with_pending_posts.save()

        def test_folio_entity_has_expected_props(self, default_user_session, default_delving_user, basic_folio):
            # TODO this should validate the response against the pydantic folio model
            response = default_user_session["client"].get(f"/{default_delving_user.username}")
            folios = response.json()["folios"]
            assert len(folios) > 0
            for folio in folios:
                assert "owner" in folio
                assert "url" in folio
                assert "sharing_url" in folio
                assert "posts" not in folio
                assert folio["url"] == f"/{default_delving_user.username}/{folio['slug']}"

        def test_folios_list_includes_owner_role_and_permissions_props(
                self, collab_folio_with_pending_posts: Folio, random_user_session,
                random_delving_user, random_users_folio: Folio):
            response = random_user_session["client"].get(f"/{random_delving_user.username}")
            json = response.json()
            assert len(json['folios']) >= 2
            assert 'owner' in json
            assert 'role' in json
            assert 'permissions' in json

        def test_folios_list_includes_correct_permissions_for_user(
                self, collab_folio_with_pending_posts: Folio, random_user_session, random_users_folio: Folio,
                random_delving_user, default_delving_user, unauthorized_user_client):
            response = random_user_session["client"].get(f"/{random_delving_user.username}")
            json = response.json()
            assert len(json['folios']) >= 2
            assert len(json['permissions']) >= 1
            'upload' in json['permissions']

            response = random_user_session["client"].get(f"/{default_delving_user.username}")
            json = response.json()
            assert len(json['folios']) >= 1
            assert len(json['permissions']) == 1
            'upload' not in json['permissions']

            random_users_folio.public = True
            random_users_folio.save()

            response = unauthorized_user_client.get(f"/{random_delving_user.username}")
            json = response.json()
            assert len(json['folios']) >= 1
            assert len(json['permissions']) == 1
            'upload' not in json['permissions']

            random_users_folio.public = False
            random_users_folio.save()

    def test_folio_includes_role_for_current_user(
            self, basic_folio, default_delving_user, default_user_session, random_users_folio, unauthorized_user_client,
            collab_folio_with_pending_posts: Folio, random_user_session, random_delving_user):

        response = default_user_session['client'].get(f"/{default_delving_user.username}")
        folios = response.json()["folios"]
        assert all(['role' in f for f in folios])

        response = random_user_session['client'].get(f"/{default_delving_user.username}")
        folios = response.json()["folios"]
        assert all(['role' in f for f in folios])

        collab_folio_with_pending_posts.update_collaborator_role(random_delving_user, ROLES.REVIEWER)
        collab_folio_with_pending_posts.save()
        response = random_user_session['client'].get(f"/{default_delving_user.username}")
        folios = response.json()["folios"]
        assert all(['role' in f for f in folios])

        random_users_folio.public = True
        random_users_folio.save()

        response = default_user_session["client"].get(f"/{random_delving_user.username}")
        folios = response.json()["folios"]
        assert all(['role' in f for f in folios])

        response = unauthorized_user_client.get(f"/{random_delving_user.username}")
        folios = response.json()["folios"]
        assert all(['role' in f for f in folios])

        # cleanup
        collab_folio_with_pending_posts.update_collaborator_role(random_delving_user, ROLES.CONTRIBUTOR)
        collab_folio_with_pending_posts.save()
        random_users_folio.public = False
        random_users_folio.save()
