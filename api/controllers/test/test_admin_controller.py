from http import HTTPStatus


def test_mark_sandbox_folios_private(random_user_session):
    task_result = random_user_session["client"].get("/task/cleanup")
    assert task_result.status_code == HTTPStatus.OK
