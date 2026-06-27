from datetime import datetime, timedelta, timezone
import json
from api.models.folio import Folio
from api.models.post import Post
from api.models.user import User, ROLES
from api.models.collaborator import COLLABORATOR_STATUS
from engine.delvewb import DelveWorkbook


def make_test_folio(session, client, filename, filepath):
    openBin = {'files': (filename,
                         open(filepath, 'rb'),
                         'application/octet-stream')}
    resp = client.post("/ingest", files=openBin)
    folios = json.loads(resp.text)
    folio = folios["folios"][0]
    return Folio.get_by_id(session, folio["folio_id"])


def create_post_from_delve_workbook(session, delvewb: DelveWorkbook, user: User, skip_scan=True):
    with open(delvewb.sheet_path, 'rb') as file_object:
        post = Post.create_post_from_file(session, file_object, delvewb.filename, user)
        post.process_raw_file(skip_scan=skip_scan)
        return post


def force_add_collaborator(folio: Folio, user: User, role: ROLES):

    # PRAGMA - This test method bypasses the invitation flow for a user and should never be used in production\

    if not folio or not isinstance(folio, Folio):
        raise Exception("Tried to add a collaborator to a folio that is not a valid Folio object or None")

    if not user or not isinstance(user, User):
        raise Exception("Tried to add a collaborator that is not a valid User object or None")

    if not role or not isinstance(role, ROLES):
        raise Exception("Tried to add a collaborator with a role that is not a valid ROLES object or None")

    folio.invite_collaborator_by_email(user.email, role)
    folio.update_collaborator_status(user, COLLABORATOR_STATUS.ACCEPTED)


def ten_minutes_ago_str():
    return (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
