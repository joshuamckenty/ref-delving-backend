from os import environ

import pytest
from api.auth import get_admin_mgmt_token
from gcp_storage_emulator.server import create_server

STORAGE_HOST = "localhost"
STORAGE_PORT = 9024


@pytest.fixture(autouse=True, scope="session")
def storage_server():
    # default_bucket parameter creates the bucket automatically
    server = create_server(STORAGE_HOST, STORAGE_PORT, in_memory=True)
    server.start()
    yield server
    server.stop()

@pytest.fixture()
def non_dev_env():
    old_env = environ.get('ENVIRONMENT', 'dev')
    environ['ENVIRONMENT'] = 'notdev'
    yield
    environ['ENVIRONMENT'] = old_env

@pytest.fixture()
def real_google_storage():
    old_storage = environ['STORAGE_EMULATOR_HOST']
    del environ['STORAGE_EMULATOR_HOST']
    yield
    environ['STORAGE_EMULATOR_HOST'] = old_storage


@pytest.fixture(scope="class")
def real_auth0():
    old_auth = environ.get('FAKE_AUTH', False)
    del environ['FAKE_AUTH']
    if hasattr(get_admin_mgmt_token, 'cache_clear'):
        get_admin_mgmt_token.cache_clear()
    yield
    if old_auth:
        environ['FAKE_AUTH'] = old_auth
    if hasattr(get_admin_mgmt_token, 'cache_clear'):
        get_admin_mgmt_token.cache_clear()
