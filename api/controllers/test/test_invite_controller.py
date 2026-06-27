from http import HTTPStatus
from os import environ
from urllib.parse import quote, urlencode

import pytest
from faker import Faker
from requests_mock.mocker import Mocker

from api.auth import delete_auth0_user
from api.controllers.invite import (decode_token, generate_token,
                                    get_admin_mgmt_token, process_invite)
from api.models.collaborator import COLLABORATOR_STATUS
from api.models.folio import Folio
from api.models.user import ROLES, User
from api.test.helpers import force_add_collaborator
from api.test.users import random_email, random_name


class TestDelvingWaitlist:

    def test_get_invite_code(self, admin_user_session, fake_delving_user):
        invite_response = admin_user_session["client"].get(
            "/invite", params={
                "email": fake_delving_user.email,
                "name": fake_delving_user.name,
                "hostname": ""})

        assert invite_response.status_code == HTTPStatus.OK
        invite = invite_response.json()
        token_details = decode_token(invite["token"])
        assert token_details["email"] == fake_delving_user.email
        assert token_details["name"] == fake_delving_user.name
        assert token_details["inviteFrom"] == "api-call"

    def test_non_admin_cannot_get_invite_code(self, session, random_user_session):
        response = random_user_session["client"].get("/invite")
        assert response.status_code == HTTPStatus.FORBIDDEN

    def test_accept_endpoint_returns_valid_token(self, real_auth0, unauthorized_user_client):
        email = random_email()
        token = generate_token(email, Faker().name())
        accept_response = unauthorized_user_client.get(
            "/accept", params={"token": token})
        assert accept_response.status_code == HTTPStatus.OK

        reset_password_url = accept_response.json()["reset_password_url"]
        assert reset_password_url[:len(
            f'https://{environ["AUTH0_DOMAIN"]}')] == f'https://{environ["AUTH0_DOMAIN"]}'
        mgmt_token = get_admin_mgmt_token()
        delete_auth0_user(mgmt_token, email)

    def test_process_invite(self, random_user_session, requests_mock: Mocker):
        auth_prefix = f'https://{environ["AUTH0_DOMAIN"]}'
        token = generate_token(
            random_user_session["email"], random_user_session["name"])
        post_mocks = [(f'{auth_prefix}/api/v2/users', {"user_id": random_user_session["sub"]}),
                      (f'{auth_prefix}/api/v2/users/{quote(random_user_session["sub"])}/roles', {}),
                      (f'{auth_prefix}/api/v2/tickets/password-change', {'ticket': f'{auth_prefix}?reset=foo'})]

        requests_mock.post(f'{auth_prefix}/oauth/token/', json={
            "access_token": "arbitrary string",
            "token_type": "Bearer",
            "expires_in": 3600,
            "refresh_token": "another arbitrary string",
            "scope": "create"
        })

        for pair in post_mocks:
            requests_mock.post(pair[0], json=pair[1])

        requests_mock.get(f'{auth_prefix}/api/v2/users-by-email', json={})

        reset_password_url = process_invite(token)
        assert reset_password_url[:len(auth_prefix)] == auth_prefix

        visited_urls = [x.url for x in requests_mock.request_history]
        for pair in post_mocks:
            assert pair[0] in visited_urls

    def test_create_waitlisted_person(self, session, unauthorized_user_client):

        waitlist_name = random_name()
        waitlist_email = random_email()
        response = unauthorized_user_client.post("/waitlist", json={"name": waitlist_name, "email": waitlist_email})

        assert response.status_code == HTTPStatus.CREATED
        matching_users = User.get_all_by(session, email=waitlist_email)
        assert len(matching_users) == 1
        user = matching_users[0]
        assert user.waitlist_signup_timestamp is not None
        assert user.name == waitlist_name
        assert user.email == waitlist_email.lower()
        assert user.user_id is not None

        duplicate_response = unauthorized_user_client.post("/waitlist", json={"name": waitlist_name, "email": waitlist_email})
        assert duplicate_response.status_code == HTTPStatus.CONFLICT
        matching_users = User.get_all_by(session, email=waitlist_email)
        assert len(matching_users) == 1

    def test_admin_can_invite_user_from_waitlist(
        self,
        session,
        admin_user_session,
        unauthorized_user_client
    ):

        waitlist_name = random_name()
        waitlist_email = random_email()

        response = admin_user_session["client"].get("/invite", params={"name": waitlist_name, "email": waitlist_email})
        assert response.status_code == HTTPStatus.OK
        assert response.json()['message'] == "User invite created and sent."

        response = unauthorized_user_client.post("/waitlist", json={"name": waitlist_name, "email": waitlist_email})
        assert response.status_code == HTTPStatus.CREATED

        response = admin_user_session["client"].get("/invite", params={"name": waitlist_name, "email": waitlist_email})
        assert response.status_code == HTTPStatus.OK
        assert response.json()['message'] == "User found on waitlist, updating"

        matching_users = User.get_all_by(session, email=waitlist_email)
        assert len(matching_users) == 1
        user = matching_users[0]
        assert user.email == waitlist_email.lower()
        assert user.waitlist_signup_timestamp is not None
        assert user.invited_timestamp is not None

    def test_invited_user_is_removed_from_waitlist(self, admin_user_session):
        waitlist_name = random_name()
        waitlist_email = random_email()

        response = admin_user_session['client'].post("/waitlist", json={"name": waitlist_name, "email": waitlist_email})
        assert response.status_code == HTTPStatus.CREATED

        response = admin_user_session["client"].get("/waitlist")
        assert response.status_code == HTTPStatus.OK

        waitlist_users = response.json()['users']

        orig_length = len(waitlist_users)

        assert orig_length >= 1
        assert waitlist_email.lower() in [user["email"] for user in waitlist_users]
        assert waitlist_name in [user["name"] for user in waitlist_users]

        invite_response = admin_user_session["client"].get("/invite", params={"name": waitlist_name, "email": waitlist_email})
        assert invite_response.status_code == HTTPStatus.OK

        response = admin_user_session["client"].get("/waitlist")
        assert response.status_code == HTTPStatus.OK

        waitlist_users = response.json()['users']

        assert len(waitlist_users) == orig_length - 1

    def test_admin_can_get_waitlist(self, session, admin_user_session):
        waitlist_name = random_name()
        waitlist_email = random_email()
        waitlist_name2 = random_name()
        waitlist_email2 = random_email()

        response = admin_user_session['client'].post("/waitlist", json={"name": waitlist_name, "email": waitlist_email})
        assert response.status_code == HTTPStatus.CREATED
        response = admin_user_session['client'].post("/waitlist", json={"name": waitlist_name2, "email": waitlist_email2})
        assert response.status_code == HTTPStatus.CREATED

        response = admin_user_session["client"].get("/waitlist")
        assert response.status_code == HTTPStatus.OK

        waitlist_users = response.json()['users']

        assert len(waitlist_users) >= 2
        assert waitlist_email.lower() in [user["email"] for user in waitlist_users]
        assert waitlist_name in [user["name"] for user in waitlist_users]
        assert waitlist_email2.lower() in [user["email"] for user in waitlist_users]
        assert waitlist_name2 in [user["name"] for user in waitlist_users]

    def test_unauthorized_user_cannot_invite_user(self, random_user_session):
        waitlist_name = random_name()
        waitlist_email = random_email()
        response = random_user_session["client"].get("/invite", params={"name": waitlist_name, "email": waitlist_email})
        assert response.status_code == HTTPStatus.FORBIDDEN

    def test_admin_can_download_waitlist_csv(self, session, admin_user_session):
        waitlist_name = random_name()
        waitlist_email = random_email()

        response = admin_user_session['client'].post("/waitlist", json={"name": waitlist_name, "email": waitlist_email})
        assert response.status_code == HTTPStatus.CREATED

        response = admin_user_session["client"].get("/waitlist", params={"format": "csv"})

        assert response.status_code == HTTPStatus.OK

        waitlist_users = response.text
        assert len(waitlist_users) >= 1
        assert waitlist_email.lower() in waitlist_users
        assert waitlist_name in waitlist_users

    def test_unauthorized_user_cannot_get_waitlist(self, session, random_user_session):
        response = random_user_session["client"].get("/waitlist")
        assert response.status_code == HTTPStatus.FORBIDDEN


class TestCollaborationInvites:

    @pytest.fixture(autouse=True)
    def setup(self, paid_delving_user):
        pass  # PRAGMA: JMC - this makes the default session a paid one

    def test_invited_email_cant_be_empy(self, default_user_session, basic_folio):
        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": "",
            "role": ROLES.CONTRIBUTOR.value})
        assert invite_response.status_code == HTTPStatus.BAD_REQUEST

    def test_get_collaboration_invite_code(self, real_auth0, session, default_user_session, default_delving_user, basic_folio):
        assert basic_folio.user_id == default_delving_user.user_id
        invited_email = random_email()
        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": invited_email,
            "role": ROLES.CONTRIBUTOR.value})

        assert invite_response.status_code == HTTPStatus.OK
        invite = invite_response.json()
        token = invite["token"]
        token_details = decode_token(token)
        assert token_details["email"] == invited_email.lower()
        assert token_details["folio_id"] == basic_folio.folio_id
        assert token_details["role"] == ROLES.CONTRIBUTOR.value
        invite_url = invite["url"]
        username = default_delving_user.username
        folio_slug = basic_folio.slug
        assert invite_url == f'/accept/collaboration/{username}/{folio_slug}?token={token}'

        invited_person = User.get_by_email(session, invited_email)
        assert invited_person is not None
        assert invited_person.email == invited_email.lower()

    def test_collaborator_contributor_is_invited(self, default_user_session, basic_folio):
        invited_email = random_email()
        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": invited_email,
            "role": ROLES.CONTRIBUTOR.value})
        assert invite_response.status_code == HTTPStatus.OK

        collaborators_response = default_user_session["client"].get(f"/folio/id/{basic_folio.folio_id}/collaborators")
        assert collaborators_response.status_code == HTTPStatus.OK
        collaborators_dict = collaborators_response.json()
        assert collaborators_dict["folio_id"] == basic_folio.folio_id
        collaborators = collaborators_dict["collaborators"]
        invitation = [invite for invite in collaborators if invite['email'] == invited_email.lower()][0]
        assert invitation is not None
        assert invitation["status"] == COLLABORATOR_STATUS.PENDING.value
        assert invitation["role"] == ROLES.CONTRIBUTOR.value
        assert invitation["invited_timestamp"] is not None

    def test_collaborator_reviewer_is_invited(self, default_user_session, basic_folio):
        invited_email = random_email()
        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": invited_email,
            "role": ROLES.REVIEWER.value})
        assert invite_response.status_code == HTTPStatus.OK

        collaborators_response = default_user_session["client"].get(f"/folio/id/{basic_folio.folio_id}/collaborators")
        assert collaborators_response.status_code == HTTPStatus.OK
        collaborators_dict = collaborators_response.json()
        assert collaborators_dict["folio_id"] == basic_folio.folio_id
        collaborators = collaborators_dict["collaborators"]
        invitation = [invite for invite in collaborators if invite['email'] == invited_email.lower()][0]
        assert invitation is not None
        assert invitation["status"] == COLLABORATOR_STATUS.PENDING.value
        assert invitation["role"] == ROLES.REVIEWER.value
        assert invitation["invited_timestamp"] is not None

    def test_collaborator_cant_be_invited_twice(self, real_auth0, default_user_session, basic_folio):
        invited_email = random_email()
        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": invited_email,
            "role": "contributor"})
        assert invite_response.status_code == HTTPStatus.OK

        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": invited_email,
            "role": "contributor"})
        assert invite_response.status_code == HTTPStatus.CONFLICT

    def test_reinviting_collaborator_with_different_role(self, default_user_session, basic_folio):
        invited_email = random_email()
        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": invited_email,
            "role": "contributor"})
        assert invite_response.status_code == HTTPStatus.OK

        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": invited_email,
            "role": "editor"})
        assert invite_response.status_code == HTTPStatus.CONFLICT
        invite_response = invite_response.json()

        assert "message" in invite_response
        assert "token" in invite_response
        assert "url" in invite_response
        assert "role" in invite_response

        assert invite_response["role"] == "editor"
        assert len(invite_response["url"]) > 0
        assert len(invite_response["message"]) > 0

    def test_owner_cannot_invite_themself(self, default_delving_user, default_user_session, basic_folio):
        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": default_delving_user.email,
            "role": "contributor"})
        assert invite_response.status_code == HTTPStatus.BAD_REQUEST

    def test_decline_collaboration_invite(self, default_delving_user, default_user_session, basic_folio):
        invited_email = random_email()
        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": invited_email,
            "role": "contributor"})
        assert invite_response.status_code in [HTTPStatus.OK, HTTPStatus.CONFLICT]
        token = invite_response.json()["token"]

        decline_response = default_user_session["client"].patch(f"/accept/collaboration/{default_delving_user.username}/{basic_folio.slug}",
                                                                json={"token": token, "status": 'declined'})
        assert decline_response.status_code == HTTPStatus.OK
        declined_invite = decline_response.json()
        assert declined_invite["email"] == invited_email.lower()
        assert declined_invite["role"] == ROLES.CONTRIBUTOR.value
        assert declined_invite["status"] == COLLABORATOR_STATUS.DECLINED.value


def test_free_account_cant_invite_contributor(real_auth0, fake_delving_user, default_user_session, basic_folio):
    invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
        "email": fake_delving_user.email,
        "role": 'contributor'})
    assert invite_response.status_code == HTTPStatus.FORBIDDEN


class TestRealAuth0Collabs:

    @pytest.fixture(autouse=True)
    def setup(self, paid_delving_user):
        pass  # PRAGMA: JMC - this makes the default session a paid one

    def test_non_owners_cant_invite_collaborators(self, real_auth0, random_user_session, basic_folio):
        invited_email = random_email()
        invite_response = random_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": invited_email,
            "role": 'contributor'})
        assert invite_response.status_code == HTTPStatus.FORBIDDEN

        invite_response = random_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": invited_email,
            "role": 'reviewer'})
        assert invite_response.status_code == HTTPStatus.FORBIDDEN

    def test_invite_collaborator_by_email(self, real_auth0, fake_delving_user, default_user_session, basic_folio):
        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": fake_delving_user.email,
            "role": 'contributor'})
        assert invite_response.status_code == HTTPStatus.OK
        assert "token" in invite_response.json()

    def test_accept_collaboration_invite(
            self, real_auth0, default_delving_user, default_user_session, basic_folio):

        invited_email = random_email()

        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": invited_email,
            "role": 'contributor'})

        assert invite_response.status_code == HTTPStatus.OK
        response_json = invite_response.json()
        assert "token" in response_json
        token = invite_response.json()["token"]
        decoded_token = decode_token(response_json["token"])

        assert "email" in decoded_token
        assert decoded_token["email"] == invited_email.lower()

        invalid_accept_response = default_user_session["client"].patch(f"/accept/collaboration/{default_delving_user.username}/{basic_folio.slug}",
                                                                       json={"token": token, "status": "garbage"})
        assert invalid_accept_response.status_code == HTTPStatus.BAD_REQUEST

        accept_response = default_user_session["client"].patch(f"/accept/collaboration/{default_delving_user.username}/{basic_folio.slug}",
                                                               json={"token": token, "status": 'accepted'})
        assert accept_response.status_code == HTTPStatus.OK
        accepted_invite = accept_response.json()
        assert accepted_invite["email"] == invited_email.lower()
        assert accepted_invite["role"] == ROLES.CONTRIBUTOR.value
        assert accepted_invite["status"] == COLLABORATOR_STATUS.ACCEPTED.value

    def test_accepted_collaborator_cant_be_invited(self, real_auth0, default_delving_user, default_user_session, basic_folio):
        invited_email = random_email()
        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": invited_email,
            "role": 'contributor'})
        assert invite_response.status_code == HTTPStatus.OK
        token = invite_response.json()["token"]

        accept_response = default_user_session["client"].patch(f"/accept/collaboration/{default_delving_user.username}/{basic_folio.slug}",
                                                               json={"token": token, "status": 'accepted'})
        assert accept_response.status_code == HTTPStatus.OK

        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": invited_email,
            "role": 'contributor'})
        assert invite_response.status_code == HTTPStatus.CONFLICT

    @pytest.mark.skip(reason="TEMP: admin_user_session is returning None for current_user")
    def test_get_pending_invites(self, real_auth0, admin_user_session, default_user_session, basic_folio):
        invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
            "email": admin_user_session["email"],
            "role": 'contributor'})
        assert invite_response.status_code == HTTPStatus.OK
        pending_invites_response = admin_user_session["client"].get("/pending_folio_invites")
        assert pending_invites_response.status_code == HTTPStatus.OK
        folios = pending_invites_response.json()["folios"]
        assert len(folios) == 1
