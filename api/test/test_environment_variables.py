from os import environ

environment_vars_to_test = [
    "BETA_ROLE_ID",
    "APP_BASE_URL",
    "AUTH0_TEST_PW",
    "AUTH0_TEST_ADMIN_PW",
    "POSTMARK_SERVER_TOKEN",
    "NEW_USER_COPY_FOLIOS_FROM_USER_WITH_EMAIL",
]


def test_environment_vars_set():
    for var in environment_vars_to_test:
        assert var in environ
