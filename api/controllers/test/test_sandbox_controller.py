
import os
import urllib
from http import HTTPStatus
from os import environ

import pytest

from api.models.folio import Folio
from api.models.post import Post
from api.models.user import User
from api.test.mock_auth import get_test_token
from api.test.users import activate_client
from api.utils import hash_file_at_path
from engine.delvewb import DelveWorkbook


def sandbox_user_session(user_dict):
    user = {"sub": user_dict["user_id"],
            'name': user_dict["username"],
            "email": user_dict["email"],
            'scope': 'openid profile email'}
    token = get_test_token(user, environ.get('AUTH0_TEST_PW'))
    client = activate_client(token)
    user.update({"client": client})
    user["client"].get("/user/start")
    return user


@pytest.mark.google
def test_diff_sandbox_creates_user_and_returns_it(random_user_session):
    response = random_user_session["client"].get("/sandbox/start")
    assert response.status_code == HTTPStatus.OK
    response_json = response.json()

    for x in ["user", "status", "form"]:
        assert x in response_json

    assert "policy" in response_json["form"]
    assert "bucket" in response_json["form"]
    assert response_json["user"]["email"].startswith("anon")


@pytest.mark.google
def test_diff_sandbox_returns_existing_sandbox_user_if_exists(random_user_session):
    response = random_user_session["client"].get("/sandbox/start")
    response_json = response.json()
    sandbox_email = urllib.parse.quote_plus(response_json["user"]["email"])

    response = random_user_session["client"].get(f"/sandbox/start?email={sandbox_email}")
    assert response.status_code == HTTPStatus.OK
    second_response_json = response.json()

    assert second_response_json["user"]["email"] == response_json["user"]["email"]

    response = random_user_session["client"].get("/sandbox/start?email=no-no-no-dont-make-it")
    assert response.status_code == HTTPStatus.OK


@pytest.mark.google
def test_create_sandbox_folio_creates_folio_with_posts(random_user_session):
    create_user_response = random_user_session["client"].get("/sandbox/start")
    assert create_user_response.status_code == HTTPStatus.OK
    response_json = create_user_response.json()

    user_session = sandbox_user_session(response_json["user"])

    req_json = {
        "user": {"email": user_session["email"]},
        "left_wb_props": {'name': 'diff_wb_1.xlsx', 'hash': 'sadfiunskdjf23487'},
        "right_wb_props": {'name': 'diff_wb_2.xlsx', 'hash': 'happyfiunskdjf23487'},
    }
    create_folio_res = user_session["client"].post("/sandbox/create-folio", json=req_json)
    assert create_folio_res.status_code == HTTPStatus.OK
    response_json = create_folio_res.json()
    assert "folio" in response_json
    assert len(response_json["folio"]['posts']) == 2


@pytest.mark.google
def test_create_sandbox_folio_accepts_just_one_workbook(random_user_session):
    create_user_response = random_user_session["client"].get("/sandbox/start")
    assert create_user_response.status_code == HTTPStatus.OK
    response_json = create_user_response.json()

    user_session = sandbox_user_session(response_json["user"])

    req_json = {
        "user": {"email": user_session["email"]},
        "left_wb_props": {'name': 'diff_wb_1.xlsx', 'hash': 'sadfiunskdjf23487'},
    }
    create_folio_res = user_session["client"].post("/sandbox/create-folio", json=req_json)
    assert create_folio_res.status_code == HTTPStatus.OK
    response_json = create_folio_res.json()
    assert "folio" in response_json
    assert len(response_json["folio"]['posts']) == 1


@pytest.mark.google
def test_sandbox_user_is_limited_to_3_folios(random_user_session):
    response = random_user_session["client"].get("/sandbox/start")
    response_json = response.json()
    sandbox_email = response_json["user"]["email"]

    req_json = {
        "user": {"email": sandbox_email},
        "left_wb_props": {'name': 'diff_wb_1.xlsx', 'hash': 'sadfiunskdjf23487'},
        "right_wb_props": {'name': 'diff_wb_2.xlsx', 'hash': 'happyfiunskdjf23487'},
    }

    create_folio_res = random_user_session["client"].post("/sandbox/create-folio", json=req_json)
    assert create_folio_res.status_code == HTTPStatus.OK

    create_folio_res = random_user_session["client"].post("/sandbox/create-folio", json=req_json)
    assert create_folio_res.status_code == HTTPStatus.OK

    create_folio_res = random_user_session["client"].post("/sandbox/create-folio", json=req_json)
    assert create_folio_res.status_code == HTTPStatus.OK

    create_folio_res = random_user_session["client"].post("/sandbox/create-folio", json=req_json)
    assert create_folio_res.status_code == HTTPStatus.TOO_MANY_REQUESTS


@pytest.mark.google
def test_sandbox_user_can_be_claimed(session, random_user_session, default_user_session):
    response = random_user_session["client"].get("/sandbox/start")
    response_json = response.json()
    sandbox_email = response_json["user"]["email"]

    req_json = {
        "user": {"email": sandbox_email},
        "left_wb_props": {'name': 'diff_wb_1.xlsx', 'hash': 'sadfiunskdjf23487'},
        "right_wb_props": {'name': 'diff_wb_2.xlsx', 'hash': 'happyfiunskdjf23487'},
    }

    create_folio_res = random_user_session["client"].post("/sandbox/create-folio", json=req_json)
    assert create_folio_res.status_code == HTTPStatus.OK

    create_folio_res = random_user_session["client"].post("/sandbox/create-folio", json=req_json)
    assert create_folio_res.status_code == HTTPStatus.OK

    claim_folio_res = default_user_session["client"].get(f"/sandbox/claim-user?sandbox_user_email={urllib.parse.quote_plus(sandbox_email)}")
    assert claim_folio_res.status_code == HTTPStatus.OK

    claimed_user = User.get_by_email(session, sandbox_email)
    assert claimed_user is None

    user = User.get_by_email(session, default_user_session["email"])

    assert len(user.folios()) == 2

    for claimed_folio in user.folios():
        assert "diff-wb" in claimed_folio.slug
        assert claimed_folio.owner_username == user.username
        for post in claimed_folio.posts:
            assert post.username == user.username


@pytest.mark.google
def test_sandbox_user_has_clean_username(random_user_session):
    response = random_user_session["client"].get("/sandbox/start")
    response_json = response.json()
    assert response_json["user"]["username"].startswith("sb-")

    response = random_user_session["client"].get(f"/sandbox/start?email={urllib.parse.quote_plus(response_json['user']['email'])}")
    response_json = response.json()
    assert not response_json["user"]["username"].startswith("sb-sb-")


@pytest.mark.google
def test_claiming_sandbox_users_folios_dont_conflict_with_existing_folios_slugs(session, random_user_session, default_user_session):
    files_metadata = [{"name": "common_slug", "hash": "sadfiunskdjf23487", "message": None}]
    upload_folio_res = default_user_session["client"].post("/user/upload", json=files_metadata)
    assert upload_folio_res.status_code == HTTPStatus.OK

    user = User.get_by_email(session, default_user_session["email"])
    user_folios = user.folios()

    assert len(user_folios) == 1
    assert user_folios[0].slug == "common-slug"

    response = random_user_session["client"].get("/sandbox/start")
    response_json = response.json()
    sandbox_email = response_json["user"]["email"]

    req_json = {
        "user": {"email": sandbox_email},
        "left_wb_props": {'name': 'common_slug.xlsx', 'hash': 'sadfiunskdjf'},
        "right_wb_props": {'name': 'right_common_slug.xlsx', 'hash': 'happyfiunskdjf23487'}
    }

    create_folio_res = random_user_session["client"].post("/sandbox/create-folio", json=req_json)
    assert create_folio_res.status_code == HTTPStatus.OK

    claim_folio_res = default_user_session["client"].get(f"/sandbox/claim-user?sandbox_user_email={urllib.parse.quote_plus(sandbox_email)}")
    assert claim_folio_res.status_code == HTTPStatus.OK

    user = User.get_by_email(session, default_user_session["email"])
    assert len(user.folios()) == 2

    assert user.folios()[0].slug != user.folios()[1].slug


@pytest.mark.google
def test_sandbox_create_folio_triggers_delta_queuing(real_calc, session, random_user_session):
    previous_val = os.environ.get("QUEUES_AVAILABLE")
    environ["QUEUES_AVAILABLE"] = "True"

    create_user_response = random_user_session["client"].get("/sandbox/start")
    assert create_user_response.status_code == HTTPStatus.OK
    response_json = create_user_response.json()

    user_session = sandbox_user_session(response_json["user"])

    req_json = {
        "user": {"email": user_session["email"]},
        "left_wb_props": {'name': 'diff_wb_1.xlsx', 'hash': 'sadfiunskdjf23487'},
        "right_wb_props": {'name': 'diff_wb_2.xlsx', 'hash': 'happyfiunskdjf23487'},
    }
    create_folio_res = user_session["client"].post("/sandbox/create-folio", json=req_json)
    assert create_folio_res.status_code == HTTPStatus.OK
    response_json = create_folio_res.json()
    assert "delta" in response_json
    assert response_json["delta"]["status"] == "queued"

    environ["QUEUES_AVAILABLE"] = previous_val


@pytest.mark.google
def test_sandbox_fetch_and_scan_post(session, single_cell_a: DelveWorkbook, random_user_session, random_delving_user):
    # setup

    raw_file_hash = hash_file_at_path(single_cell_a.sheet_path)

    create_user_response = random_user_session["client"].get("/sandbox/start")
    user_session = sandbox_user_session(create_user_response.json()["user"])

    req_json = {
        "user": {"email": user_session["email"]},
        "left_wb_props": {'name': 'single_cell_a.xlsx', 'hash': raw_file_hash},
    }
    create_folio_res = user_session["client"].post("/sandbox/create-folio", json=req_json).json()

    folio = Folio.parse_obj(create_folio_res['folio'])
    folio._session = session
    post = Post.parse_obj(create_folio_res['folio']['posts'][0])
    post._session = session

    post.processed_hash = single_cell_a.hash
    post.save()
    User.claim_folio(random_delving_user, folio)
    User.claim_post(random_delving_user, post)
    post.load()

    post_id = folio.posts[0].post_id
    assert post_id is not None
    post._send_local_file_to_storage(post.blob_name, single_cell_a.sheet_path)
    # end setup
    # oof that's an expensive setup.

    scan_post_res = random_user_session["client"].get(f"/sandbox/scan/{folio.folio_id}/post/{post_id}")
    assert scan_post_res.status_code == HTTPStatus.ACCEPTED

    scan_post_res = random_user_session["client"].get(f"/sandbox/scan/{folio.folio_id}/post/{post_id}")
    assert scan_post_res.status_code == HTTPStatus.OK

    scanned_json = scan_post_res.json()
    assert scanned_json['scan_depth'] == 'shallow'

    assert all(x in scanned_json['scan'] for x in ['metadata', 'sheets', 'custom_properties', 'date_scanned', 'filename', 'mime_type'])


@pytest.mark.google
def test_sandbox_scan_task_deep_replaces_shallow(session, calculator_french_pii: DelveWorkbook, random_user_session, random_delving_user):
    # setup

    raw_file_hash = hash_file_at_path(calculator_french_pii.sheet_path)

    create_user_response = random_user_session["client"].get("/sandbox/start")
    user_session = sandbox_user_session(create_user_response.json()["user"])

    req_json = {
        "user": {"email": user_session["email"]},
        "left_wb_props": {'name': 'calculator_french_pii.xlsx', 'hash': raw_file_hash},
    }
    create_folio_res = user_session["client"].post("/sandbox/create-folio", json=req_json).json()

    folio = Folio.parse_obj(create_folio_res['folio'])
    folio._session = session
    post = Post.parse_obj(create_folio_res['folio']['posts'][0])
    post._session = session

    post.processed_hash = calculator_french_pii.hash
    post.save()
    User.claim_folio(random_delving_user, folio)
    User.claim_post(random_delving_user, post)
    post.load()

    post_id = folio.posts[0].post_id
    assert post_id is not None
    post._send_local_file_to_storage(post.blob_name, calculator_french_pii.sheet_path)
    # end setup

    # must call twice to get scan complete
    scan_post_res = random_user_session["client"].get(f"/sandbox/scan/{folio.folio_id}/post/{post_id}")
    scan_post_res = random_user_session["client"].get(f"/sandbox/scan/{folio.folio_id}/post/{post_id}")
    assert scan_post_res.status_code == HTTPStatus.OK

    scanned_json = scan_post_res.json()
    assert scanned_json['scan_depth'] == 'shallow'
    assert scanned_json['scan']['sheets'][3]['pii_detected'] == False

    scan_post_res = random_user_session["client"].get(f"/sandbox/scan/{folio.folio_id}/post/{post_id}?scan_depth=deep")
    scan_post_res = random_user_session["client"].get(f"/sandbox/scan/{folio.folio_id}/post/{post_id}?scan_depth=deep")
    assert scan_post_res.status_code == HTTPStatus.OK

    scanned_json = scan_post_res.json()
    assert scanned_json['scan_depth'] == 'deep'
    assert all([k in scanned_json['scan']['sheets'][3]['pii_detected'] for k in ['summary', 'results']])
