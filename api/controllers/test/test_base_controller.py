from api.auth import get_auth0_sdk, get_test_auth0_sdk


def test_auth0_is_patched():
    auth0 = get_test_auth0_sdk()
    assert auth0.jwks['keys'][0]['kid'] == "sample-key-id"


# def test_performance_headers_are_acceptable(default_user_session):
#     resp = default_user_session["client"].get("/")
#     assert "Server-timing" in resp.headers
#     server_timings = resp.headers["Server-timing"].split(",")
#     for timing in server_timings:
#         name, metrics = timing.split(";")
#         _, duration = metrics.split("=")
#         if name == "db_exec":
#             assert float(duration) < 1.0
