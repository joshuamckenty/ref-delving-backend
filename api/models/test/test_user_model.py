from os import environ

import pytest

from api.auth import DelvingFakeAuth0User
from api.models.collaborator import COLLABORATOR_STATUS
from api.models.folio import Folio
from api.models.user import ROLES, User
from api.test.helpers import force_add_collaborator
from api.test.users import random_email


def test_user_init_from_params(session):
    user = User(session=session, name="foo", auth0id="bar", username="baz", email="greeble")
    # TODO: Init with params bypasses username uniqueness check
    assert user.name == "foo"


def test_create_user(session):
    user = User.create_user(session=session, name="foo", auth0id="bar", username="baz", email="greeble")
    assert user.name == "foo"


def test_user_init_from_Auth0User_kwargs(session, auth0_test_user):
    first_username = User.generate_username_from_string(session, auth0_test_user.email)
    kwargs = {"user_id": "notAuth0",
              "name": auth0_test_user.email,
              "email": auth0_test_user.email,
              "username": first_username}
    # TODO: Init with kwargs bypasses username uniqueness check
    first_user = User(session=session, **kwargs)
    first_user.save()


def test_get_or_create_from_auth0_user(session, auth0_test_user):
    second_user = User.get_or_create_from_auth0_user(session, auth0_test_user)
    second_user.save()
    assert second_user is not None
    assert isinstance(second_user, User)
    assert auth0_test_user.id in second_user.auth0ids
    assert second_user.username is not None


def test_get_or_create_from_auth0_user_will_not_create_dupes(session, auth0_test_user):
    email = auth0_test_user.email
    user = User.get_by_email(session, email, create_if_missing=True)
    assert user.name == None
    User.get_or_create_from_auth0_user(session, auth0_test_user)
    users_with_email = User.get_all_by(session, email=email)
    assert len(users_with_email) == 1
    assert users_with_email[0].name == auth0_test_user.retrieve_name()
    assert users_with_email[0].auth0id == auth0_test_user.id


def test_get_or_create_from_auth0_user_is_case_insensitive(session, auth0_test_user):
    email = auth0_test_user.email
    email_upper = email.upper()

    User.get_by_email(session, email=email, create_if_missing=True)
    all_users = User.get_all_by(session)
    assert len(all_users) == 1

    User.get_by_email(session, email=email_upper, create_if_missing=True)
    all_users = User.get_all_by(session)
    assert len(all_users) == 1

    User.get_or_create_from_auth0_user(session, auth0_test_user)
    all_users = User.get_all_by(session)
    assert len(all_users) == 1

    assert all_users[0].name == auth0_test_user.retrieve_name()
    assert all_users[0].auth0id == auth0_test_user.id
    assert all_users[0].username == 'fakeuser'


def test_generate_username_from_string(session, auth0_test_user):
    username = User.generate_username_from_string(session, auth0_test_user.email)
    assert username == "fakeuser"


def test_user_names_wont_have_reserved_words():
    # FIXME: BROKEN, not failing in the expected way
    with pytest.raises(Exception):
        User.create("Delving", "delving@example.com")

    with pytest.raises(Exception):
        User.create("P1ec3 of sHit", "delving@example.com")


def test_candidate_username_is_valid(session):
    for word in [
        "delving",
        "excel",
        "microsoft",
        "office",
        "spreadsheet",
        "xlsx",
        "xls",
        "about",
        "careers",
        "faq",
        "privacy",
        "terms",
        "legal",
        "pilot",
        "beta",
        "P1ec3 of sHit",
        "-apple",
        "apple-",
        "\*😎",  # noqa
        "ab",
            "0123456789abcdefghij0123456789-32"]:
        (available, reason) = User.candidate_username_is_valid(session, word)
        assert not available

    assert (True, '') == User.candidate_username_is_valid(session, "test-username")


def test_username_is_unique(session, auth0_test_user):
    user = User.get_or_create_from_auth0_user(session, auth0_test_user)
    user.save()
    assert user is not None
    assert user.username == 'fakeuser'

    auth0_test_user2 = DelvingFakeAuth0User(**{
        "sub": "fake_user_id_2",
        "name": "Fake Test User 2",
        "https://github.com/dorinclisu/fastapi-auth0/email": "fakeuser@anotherexample.com"})

    user2 = User.get_or_create_from_auth0_user(session, auth0_test_user2)
    user2.save()
    assert user2 is not None

    users = User.get_all_by(session)
    assert len(users) == 2

    assert user2.username == 'fakeuser-1'


def test_username_can_be_changed(session, auth0_test_user):
    user = User.get_or_create_from_auth0_user(session, auth0_test_user)
    user.save()
    assert user is not None
    assert user.username == 'fakeuser'
    user.username = "test-user-renamed"
    user.save()
    assert user.username == 'test-user-renamed'


def test_public_folios_only_returns_public_folios(
    default_delving_user: User,
    basic_folio: Folio,
    collab_folio_with_pending_posts: Folio,
    random_delving_user: User,
    unknown_delving_user: User
):

    basic_folio.public = True
    basic_folio.save()
    assert len(default_delving_user.public_folios()) == 1
    assert len(unknown_delving_user.public_folios()) == 0
    basic_folio.public = False
    basic_folio.save()


def test_folios_returns_owned_and_collaborating_folios(
    default_delving_user: User,
    random_delving_user: User,
    basic_folio: Folio,
    collab_folio_with_pending_posts: Folio
):

    assert len(default_delving_user.folios()) == 2
    assert len(random_delving_user.folios()) == 1


def test_folios_visible_to_user(
    default_delving_user: User,
    random_delving_user: User,
    basic_folio: Folio,
    random_users_folio: Folio
):

    assert len(default_delving_user.folios_visible_to_user(random_delving_user)) == 0
    basic_folio.public = True
    basic_folio.save()
    assert len(default_delving_user.folios_visible_to_user(random_delving_user)) == 1
    assert len(random_delving_user.folios_visible_to_user(default_delving_user)) == 0
    random_users_folio.public = True
    random_users_folio.save()
    assert len(random_delving_user.folios_visible_to_user(default_delving_user)) == 1
    random_users_folio.public = False
    random_users_folio.save()

    force_add_collaborator(random_users_folio, default_delving_user, ROLES.REVIEWER)
    assert len(random_delving_user.folios_visible_to_user(default_delving_user)) == 1
    random_users_folio.remove_collaborator(default_delving_user)


def test_get_users_accounts(default_delving_user: User, paid_delving_user: User):
    accounts = list(paid_delving_user.get_accounts())
    assert accounts[0].stripe_subscription_id is not None
    # print(f"User's accounts: {list(paid_delving_user.get_accounts())}")
