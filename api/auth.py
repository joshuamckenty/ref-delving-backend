import functools
import json
from os import environ
from unittest.mock import patch
from uuid import uuid1

import redis
from auth0.v3.management import Tickets, Users, UsersByEmail
from fastapi_auth0 import Auth0, Auth0User
from fastapi_auth0.auth import Auth0HTTPBearer
from oauth_token_cache import OAuthTokenCache

from api.test.mock_auth import (MockResponse, get_auth_token, get_jwk,
                                get_mock_token, get_public_key, get_test_token)

TEMP_PASSWORD_PREFIX = "Number0SpecialChar!"  # pragma: allowlist secret


class DelvingAuth0User(Auth0User):

    def retrieve_name(self):
        mgmt_token = get_admin_mgmt_token()
        return get_auth0_user_details(mgmt_token, self.email)["name"]


class DelvingFakeAuth0User(DelvingAuth0User):

    def retrieve_name(self):
        return self.email


@functools.lru_cache()
def get_auth0_sdk():
    return Auth0(domain=environ["AUTH0_DOMAIN"],
                 api_audience=environ["AUTH0_API_AUDIENCE"],
                 scopes={
        'read:users': '',
        'openid profile email': '',
        'admin:invites': '',
        'admin:super': ''
    }, auth0user_model=DelvingAuth0User)


@functools.lru_cache()
def get_test_auth0_sdk():
    with patch('fastapi_auth0.auth.urllib.request.urlopen') as mock_url:
        mock_url.return_value = MockResponse(
            json.dumps({"keys": [get_jwk(get_public_key())]}))
        return Auth0(domain=environ["AUTH0_DOMAIN"],
                     api_audience=environ["AUTH0_API_AUDIENCE"],
                     scopes={
            'read:users': '',
            'openid profile email': '',
            'admin:invites': '',
            'admin:super': ''
        }, auth0user_model=DelvingFakeAuth0User)


@functools.lru_cache()
def get_auth0_guest_sdk():
    return Auth0(domain=environ["AUTH0_DOMAIN"],
                 api_audience=environ["AUTH0_API_AUDIENCE"],
                 auto_error=False,
                 auth0user_model=DelvingAuth0User
                 )


@functools.lru_cache()
def get_test_auth0_guest_sdk():
    with patch('fastapi_auth0.auth.urllib.request.urlopen') as mock_url:
        mock_url.return_value = MockResponse(
            json.dumps({"keys": [get_jwk(get_public_key())]}))
        return Auth0(domain=environ["AUTH0_DOMAIN"],
                     api_audience=environ["AUTH0_API_AUDIENCE"],
                     auto_error=False,
                     auth0user_model=DelvingFakeAuth0User
                     )


redis_client = redis.Redis.from_url(
    environ['REDIS_URL'], decode_responses=True)


# @functools.lru_cache() -- removing outer cache. We'll check the timing of the redis query.
def get_admin_mgmt_token():
    token_provider = OAuthTokenCache(
        client_id=environ["AUTH0_CLIENT_ID"],
        client_secret=environ["AUTH0_CLIENT_SECRET"],
        token_url=f'https://{environ["AUTH0_DOMAIN"]}/oauth/token/',
        redis_client=redis_client,
    )   # https://github.com/NikolaiGulatz/oauth-token-cache  #pragma link to library.

    mgmt_api_token = token_provider.token(
        audience=f"https://{environ['AUTH0_DOMAIN']}/api/v2/")
    return mgmt_api_token.access_token


def create_auth0_user(auth0_mgmt_token, email, name=None, user_pw=None):
    if not name:
        name = email
    if not user_pw:
        user_pw = f'{TEMP_PASSWORD_PREFIX}-{str(uuid1())}'
    user_api_client = Users(environ["AUTH0_DOMAIN"], auth0_mgmt_token)
    user_response = user_api_client.create({
        "email": email,
        "email_verified": True,
        "name": name,
        "connection": "Username-Password-Authentication",
        "password": user_pw,
        "verify_email": False
    })
    return user_response["user_id"]


def delete_auth0_user(auth0_mgmt_token, email):
    user_res = UsersByEmail(
        environ["AUTH0_DOMAIN"], auth0_mgmt_token).search_users_by_email(email)
    users = Users(environ["AUTH0_DOMAIN"], auth0_mgmt_token)
    for user in user_res:
        users.delete(user["user_id"])


def add_auth0_role(auth0_mgmt_token, user_id, role_id):
    user_api_client = Users(environ["AUTH0_DOMAIN"], auth0_mgmt_token)
    user_api_client.add_roles(user_id, [role_id])


def get_auth0_user_details(auth0_mgmt_token, user_email):
    user_res = UsersByEmail(
        environ["AUTH0_DOMAIN"], auth0_mgmt_token).search_users_by_email(user_email)
    if not user_res:
        return {}
    return user_res[0]


def generate_password_reset_link(auth0_mgmt_token, user_id):
    target_client_id = environ["AUTH0_CLIENT_ID"]
    ticket_api_client = Tickets(environ["AUTH0_DOMAIN"], auth0_mgmt_token)
    ticket_url_response = ticket_api_client.create_pswd_change({
        'client_id': target_client_id,
        'mark_email_as_verified': True,
        'includeEmailInRedirect': True,
        'user_id': user_id, })
    return ticket_url_response["ticket"]


__exports__ = [Auth0User, DelvingAuth0User,
               DelvingFakeAuth0User, get_mock_token, get_test_token, get_auth_token, Auth0HTTPBearer]
