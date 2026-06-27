import functools
import json
from os import environ

import jwt
import requests
from cryptography.hazmat.primitives.asymmetric import rsa
from joblib import Memory
from jwt.utils import to_base64url_uint

memory = Memory("cachedir")


ALGORITHM = "RS256"
PUBLIC_KEY_ID = "sample-key-id"


@memory.cache
def generate_public_private_key_pair():
    private_key = rsa.generate_private_key(
        public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    return (public_key, private_key)


public_key = None
private_key = None


def get_public_key():
    global private_key, public_key
    if not public_key:
        (public_key, private_key) = generate_public_private_key_pair()
    return public_key


def get_private_key():
    global private_key, public_key
    if not private_key:
        (public_key, private_key) = generate_public_private_key_pair()
    return private_key


def encode_token(payload):
    return jwt.encode(
        payload=payload,
        key=get_private_key(),  # The private key created in the previous step
        algorithm=ALGORITHM,
        headers={
            "kid": PUBLIC_KEY_ID,
        },
    )


def get_test_token(user_dict, user_pw=""):
    if environ.get("FAKE_AUTH", False):
        return get_mock_token(user_dict)
    return get_auth_token(user_dict["email"], user_pw)


def get_mock_token(user_dict):
    user_dict.update({"iss": f'https://{environ["AUTH0_DOMAIN"]}/',
                      "aud": environ["AUTH0_API_AUDIENCE"],
                      "iat": 0,  # Issued a long time ago: 1/1/1970
                      "exp": 9999999999,  # One long-lasting token, expiring 11/20/2286)
                      "https://github.com/dorinclisu/fastapi-auth0/email": user_dict["email"]
                      })
    return encode_token(user_dict)


@functools.lru_cache
def get_auth_token(email, user_pw):
    client_id = environ.get("AUTH0_CLIENT_ID")
    client_secret = environ.get("AUTH0_CLIENT_SECRET")
    scope = "read:users openid profile email admin:invites admin:super"
    url = f'https://{environ["AUTH0_DOMAIN"]}/oauth/token'
    headers = {'content-type': 'application/json'}
    parameter = {"client_id": client_id,
                 "client_secret": client_secret,
                 "audience": environ['AUTH0_API_AUDIENCE'],
                 "grant_type": "password",
                 "username": email,
                 "password": user_pw, "scope": scope}
    responseDICT = json.loads(requests.post(
        url, json=parameter, headers=headers).text)
    return responseDICT.get('access_token', '')


@functools.lru_cache
def get_jwk(public_key):
    public_numbers = public_key.public_numbers()
    return {
        "kid": PUBLIC_KEY_ID,  # Public key id constant from previous step
        "alg": ALGORITHM,  # Algorithm constant from previous step
        "kty": "RSA",
        "use": "sig",
        "n": to_base64url_uint(public_numbers.n).decode("ascii"),
        "e": to_base64url_uint(public_numbers.e).decode("ascii"),
    }


class MockResponse(object):
    def __init__(self, resp_data, code=200, msg='OK'):
        self.resp_data = resp_data
        self.code = code
        self.msg = msg
        self.headers = {'content-type': 'text/plain; charset=utf-8'}

    def read(self):
        return self.resp_data

    def getcode(self):
        return self.code
