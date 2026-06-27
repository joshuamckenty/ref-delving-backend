

from http import HTTPStatus

from api.models.account import Account


def test_account_can_have_members_added(session, default_delving_user, default_user_session, random_delving_user):
    account = Account.create_account(session=session, owner_user=default_delving_user)

    result = default_user_session["client"].put(
        f"/account/{account.account_id}/add_members", json={"members": [{"email": random_delving_user.email}]})
    assert result.status_code == HTTPStatus.OK

    account.load()
    assert random_delving_user.email in [m.object.email for m in account.members]

    result = default_user_session["client"].put(
        f"/account/{account.account_id}/add_members", json={"members": [{"email": random_delving_user.email}]})
    assert result.status_code == HTTPStatus.OK
    account.load()
    assert [m.object.email for m in account.members].count(random_delving_user.email) == 1


def test_account_can_have_members_removed(session, default_delving_user, default_user_session, random_delving_user):
    account = Account.create_account(session=session, owner_user=default_delving_user)

    result = default_user_session["client"].put(
        f"/account/{account.account_id}/add_members", json={"members": [{"email": random_delving_user.email}]})
    assert result.status_code == HTTPStatus.OK

    account.load()
    assert random_delving_user.email in [m.object.email for m in account.members]

    remove_result = default_user_session["client"].delete(
        f"/account/{account.account_id}/remove_members", json={"members": [{"email": random_delving_user.email}]})
    assert remove_result.status_code == HTTPStatus.OK

    account.load()
    assert random_delving_user.email not in [m.object.email for m in account.members]
