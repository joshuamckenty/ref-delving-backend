
import functools
import secrets
from contextlib import contextmanager
from os import environ
from secrets import token_urlsafe
from typing import Generator

import pytest
from faker import Faker
from fastapi.testclient import TestClient

from api.api import start_app
from api.auth import (DelvingFakeAuth0User, get_admin_mgmt_token,
                      get_auth0_guest_sdk, get_auth0_sdk, get_mock_token,
                      get_test_auth0_guest_sdk, get_test_auth0_sdk)
from api.models.account import INDIVIDUAL_ACCOUNT, Account
from api.models.user import User
from api.test.mock_auth import get_test_token

BETA_ROLE_ID = "rol_C9Du7GDTcCWCuvy4"
TESTMAILAPP_MAILBOX_PREFIX = "v7ltc"


@pytest.fixture(scope="class")
def default_user_session():
    user = {"sub": "auth0|61cbea38c5a098006b02918f",  # notAuth0|default-user",
            'name': "Josh McKenty",
            "email": "joshua.mckenty+test1@delving.co",
            'scope': 'openid profile email'}
    token = get_test_token(user, environ.get('AUTH0_TEST_PW'))
    client = activate_client(token)
    user.update({"client": client})
    user["client"].get("/user/start")
    return user


@contextmanager
def delving_user(session, user_id="fake_user_id", name="Fake Test User", email="fakeuser@example.com") -> Generator[User, None, None]:
    kwargs = {"user_id": user_id,
              "auth0id": user_id,
              "name": name,
              "email": email,
              "username": User.generate_username_from_string(session, name)}
    user = User(session=session, **kwargs)
    user.save()
    yield user


@pytest.fixture(scope='class')
def default_delving_user(session):
    with delving_user(session, user_id="auth0|61cbea38c5a098006b02918f",  # notAuth0|default-user",
                      name="Josh McKenty",
                      email="joshua.mckenty+test1@delving.co") as user:
        yield user


@pytest.fixture(scope='class')
def paid_delving_user(session, default_delving_user):
    TEST_SUBSCRIPTION_ID = "si_OFRQdy9CvDryhs"  # "si_NBhwPX6SEzMLDA"
    account = Account.create_account(
        session=session,
        owner_user=default_delving_user,
        plan_type=INDIVIDUAL_ACCOUNT,
        stripe_subscription_id=TEST_SUBSCRIPTION_ID)
    yield account.members[0].object


@pytest.fixture(scope='class')
def random_delving_user(session, random_user_session):
    with delving_user(session, user_id=random_user_session["sub"],
                      name=random_user_session["name"],
                      email=random_user_session["email"]) as user:
        yield user


@pytest.fixture(scope='class')
def unknown_delving_user(session, unknown_user_session):
    with delving_user(session, user_id=unknown_user_session["sub"],
                      name=unknown_user_session["name"],
                      email=unknown_user_session["email"]) as user:
        yield user


@pytest.fixture(scope="function")
def unauthorized_user_client():
    # TODO: JMC - This needs to use the same code path as the other testclient!!
    tc = TestClient(start_app())
    return tc


@pytest.fixture(scope="class")
def admin_user_session():
    user = {"sub": "auth0|6204505a72b87100685c7e0d",
            'name': "Josh McKenty Admin",
            "email": "joshua.mckenty+admin@delving.co",
            'scope': 'openid profile email admin:invites admin:super'}
    token = get_test_token(user, environ.get('AUTH0_TEST_ADMIN_PW'))
    client = activate_client(token)
    user.update({"client": client})
    user["client"].get("/user/start")
    return user


@pytest.fixture(scope="class")
def random_user_session():
    email = random_email().lower()
    user = {"sub": f"notAuth0|{token_urlsafe(24)}",
            'name': email,
            "email": email,
            'scope': 'openid profile email'}
    token = get_test_token(user, environ.get('AUTH0_TEST_PW'))
    client = activate_client(token)
    user.update({"client": client})
    user["client"].get("/user/start")
    return user


@pytest.fixture(scope="class")
def unknown_user_session():
    email = random_email().lower()
    user = {"sub": f"notAuth0|{token_urlsafe(24)}",
            'name': email,
            "email": email,
            'scope': 'openid profile email'}
    token = get_test_token(user, environ.get('AUTH0_TEST_PW'))
    client = activate_client(token)
    user.update({"client": client})
    user["client"].get("/user/start")
    return user


@pytest.fixture(scope="function")
def auth0_test_user():
    return DelvingFakeAuth0User(**{"sub": "fake_user_id",
                                   "name": "Fake Test User",
                                   "https://github.com/dorinclisu/fastapi-auth0/email": "fakeuser@example.com"})


@pytest.fixture(scope='class')
def class_level_user(session):
    with delving_user(session) as user:
        yield user


@pytest.fixture(scope='class')
def fake_delving_user(session):
    with delving_user(session) as user:
        yield user


app = None


def activate_client(token):
    global app
    if app is None:
        app = start_app()
    if environ.get('FAKE_AUTH', False):
        app.dependency_overrides[get_auth0_sdk] = get_test_auth0_sdk
        app.dependency_overrides[get_auth0_guest_sdk] = get_test_auth0_guest_sdk
    else:
        app.dependency_overrides.pop(get_auth0_sdk, None)
        app.dependency_overrides.pop(get_auth0_guest_sdk, None)
    client = TestClient(app)
    headers = {'authorization': f"Bearer {token}"}
    client.headers = headers
    client.get("/cachedisable")
    return client


def random_name():
    special_name = f'{Faker().name().replace(" ", "_")}_{secrets.token_hex(4)}'
    return special_name


def random_email():
    fake_name = random_name()
    return f"{TESTMAILAPP_MAILBOX_PREFIX}.{fake_name}@inbox.testmail.app"


@pytest.fixture(scope="session")
def auth0_mgmt_token():
    return get_admin_mgmt_token()
