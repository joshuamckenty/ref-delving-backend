from http import HTTPStatus
from os import environ
from pprint import pprint

import pytest
from httpx import request

from api.models.folio import Folio
from api.models.post import FileStatus
from api.models.user import User
from engine.literals import MIME_TYPE_XLSX


@pytest.mark.google
def test_user_can_generate_signed_upload_url(real_google_storage, random_user_session):
    params = {'filename_foo.xlsx': 'sadfiunskdjf23487'}
    upload_form_result = random_user_session["client"].post("/user/upload", json=params)
    assert upload_form_result.status_code == HTTPStatus.OK
    upload_form = upload_form_result.json()["form"]
    assert set(["bucket", "policy", "signature",
               "GoogleAccessId"]).issubset(set(upload_form))


@pytest.mark.google
def test_user_upload(real_google_storage, session, default_user_session, default_delving_user):
    names_and_hashes = {'filename_foo.xlsx': 'sadfiunskdjf23487', 'second_filename.xlsx': "5"}
    user_upload_result = default_user_session["client"].post("/user/upload", json=names_and_hashes)
    assert user_upload_result.status_code == HTTPStatus.OK
    new_folio_id = user_upload_result.json()["folio"]["folio_id"]
    folio = Folio.get_by_id(session, new_folio_id)
    # everybody owns everybody: user owns folio and both posts
    # folio owns both posts
    folio_owner = folio.owner_rel.subject
    assert folio_owner.user_id == default_delving_user.user_id
    assert len(folio.posts) == 2
    for post in folio.posts:
        user_owner_found = False
        folio_owner_found = False
        assert post.file_status == FileStatus.UPLOAD_PENDING.value
        assert len(post.owner_rels) == 2
        for owner_edge in post.owner_rels:
            if isinstance(owner_edge.subject, User):
                assert owner_edge.subject.user_id == default_delving_user.user_id
                user_owner_found = True
            if isinstance(owner_edge.subject, Folio):
                assert owner_edge.subject.folio_id == folio.folio_id
                folio_owner_found = True
        assert user_owner_found
        assert folio_owner_found


@pytest.mark.skip('BITROTTED')
def test_user_can_upload_using_policy_doc(real_google_storage, random_user_session, single_cell_a):
    if not environ.get('GOOGLE_APPLICATION_CREDENTIALS'):
        pytest.skip("Can't test signed uploads without full google credentials set")
    params = {"single_cell.a.xlsx": 'sadfiunskdjf23487'}
    upload_form = random_user_session["client"].post("/user/upload", json=params).json()
    data = dict(upload_form)
    files = {'file': ("single_cell.a.xlsx", open(
        single_cell_a.sheet_path, 'rb'),
        'application/octet-stream')}
    data["key"] = "single_cell.a.xlsx"
    data["content-disposition"] = "attachment"
    data["content-type"] = MIME_TYPE_XLSX
    resp = request("POST", f"https://{upload_form['bucket']}.storage.googleapis.com",
                   data=data, files=files)
    assert resp.status_code == 204


@pytest.mark.skip("Incomplete")
def test_user_can_create_post_via_policy_doc_upload():
    # 1. API call with target folio by name (new or existing)
    # 2. Ensures folio exists, (optionally dispatches a future task to sanity check this...)
    #  returns json with:
    #  policy doc for upload and folio-id-prefix for filenames in upload batch
    # 3. Frontend uploads into the bucket, using prefix, calls backend to finalize (with bucket and prefix)
    # 4. Backend creates a post for each file found in the bucket, adds them to the folio, returns folio model
    pass


@pytest.mark.skip("Incomplete")
def test_uploads_have_correct_metadata(random_user_session, single_cell_a):
    # Upload file
    # check content_type=SPREADSHEET_TYPE
    # check content_disposition = f"attachment; filename=\"{filename}\""
    # check filename matches post file naming...
    pass


def test_user_created_by_callback(session, random_user_session):
    session_result = random_user_session["client"].get("/user/start")
    assert session_result.status_code == HTTPStatus.OK

    user = User.get_by_email(session, random_user_session["email"])
    assert user.user_id is not None


def test_user_start_from_auth0id(session, default_user_session):
    user = User.get_by_email(session, default_user_session["email"])
    username = user.username
    email = user.email
    user_id = user.user_id
    name = user.name

    result = default_user_session["client"].get("/user/start")
    assert result.status_code == HTTPStatus.OK
    user_json = result.json()["user"]
    assert email == user_json["email"]
    assert user_id == user_json["user_id"]
    assert name in user_json["name"]
    assert username in user_json["username"]


def test_username_can_be_changed(session, default_user_session):
    result = default_user_session["client"].patch(
        "/user/me", json={"username": "fakeuser_renamed"})

    assert result.status_code == HTTPStatus.OK
    assert result.json()["user"]["username"] == "fakeuser_renamed"
    assert User.get_by_email(session, default_user_session["email"]).username == "fakeuser_renamed"


def test_username_is_available(session, default_user_session):
    result = default_user_session["client"].get(
        "/user/usernames?check=fakeuser")

    assert result.status_code == HTTPStatus.OK
    assert result.json()["available"] is True

    result = default_user_session["client"].get(
        "/user/usernames?check=fakeuser-")

    assert result.status_code == HTTPStatus.CONFLICT
    assert result.json()["available"] is False

    result = default_user_session["client"].get(
        "/user/usernames?check=delving")

    assert result.status_code == HTTPStatus.CONFLICT
    assert result.json()["available"] is False

    result = default_user_session["client"].get(
        "/user/usernames?check=joshua-mckenty-test1")

    assert result.status_code == HTTPStatus.CONFLICT
    assert result.json()["suggested_username"] == 'joshua-mckenty-test1-1'


def test_fetch_non_existent_user(session, default_user_session):
    result = default_user_session["client"].get(
        "/test-non-existent-user-hzvbpnqbce-wzztytuckh")

    assert result.status_code == HTTPStatus.NOT_FOUND


def test_user_can_get_pw_reset_url(real_auth0, default_user_session):
    result = default_user_session["client"].get("/user/me/reset_password")
    # PRAGMA: This test doesn't have a real auth0 account to be tested with
    #         so we are only checking that the request from auth0 succeeds
    assert result.status_code == HTTPStatus.OK


def test_sample_folio_task(default_user_session, default_delving_user, random_delving_user, basic_folio):
    old_email = environ.get("NEW_USER_COPY_FOLIOS_FROM_USER_WITH_EMAIL", "")
    environ["NEW_USER_COPY_FOLIOS_FROM_USER_WITH_EMAIL"] = default_delving_user.email

    assert len(random_delving_user.folios()) == 0

    user_id = random_delving_user.user_id
    result = default_user_session["client"].get(f"/task/user/add-sample-folios/{user_id}")
    assert result.status_code == HTTPStatus.OK
    assert len(random_delving_user.folios()) == 1

    result = default_user_session["client"].get(f"/task/user/add-sample-folios/{user_id}")
    assert result.status_code == HTTPStatus.OK
    assert len(random_delving_user.folios()) == 1

    environ["NEW_USER_COPY_FOLIOS_FROM_USER_WITH_EMAIL"] = old_email
