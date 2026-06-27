from http import HTTPStatus
from pathlib import Path
from typing import Optional

import namesgenerator
import sentry_sdk
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from slugify import slugify

from api.comms import try_webhook_announce
from api.controllers.depends import (allowed_folio, allowed_post,
                                     get_db_session, get_delving_user,
                                     implicit_scheme)
from api.models import get_graph_client
from api.models.delta_record import DeltaRecord
from api.models.folio import Folio
from api.models.post import Post
from api.models.scan import ScanDepth, ScanStatus, WorkbookScanResult
from api.models.user import User
from engine.literals import SUPPORTED_FILE_EXTENSIONS

SANDBOX_SCAN_FOLIO_LIFETIME_SECS = 3600

router = APIRouter(dependencies=[Depends(implicit_scheme)], tags=["sandbox"])
public_router = APIRouter(tags=["sandbox"])


def generate_anon_email(type="diff"):
    return f"anon+{namesgenerator.get_random_name()}@delving.com"


def claim_user_contents(session, user, user_to_claim):
    query_str = f"MATCH (n)<-[r1:OWNS]-(p1:person {{ user_id: '{user_to_claim.user_id}' }}) \
                  MATCH (p2:person {{ user_id: '{user.user_id}' }}) \
                  MERGE (p2)-[r2:OWNS]->(n) \
                  SET r2=r1 \
                  SET n.owner=p2.user_id \
                  DELETE r1"
    get_graph_client().query(session, query_str)
    # TODO: Fix name collisions on claimed folios


def delete_claimed_user(session, user_to_claim):
    query_str = f"MATCH (p:person {{ user_id: '{user_to_claim.user_id}' }}) \
                  DETACH DELETE p"
    get_graph_client().query(session, query_str)


def fix_user_conflicting_folios(session, user):
    folios = user.folios()

    def sort_by_created_date(folio):
        return folio.owner_rel.date_claimed
    folios.sort(key=sort_by_created_date, reverse=False)  # sort folios by date created, oldest first
    folio_slugs_processed = []
    for folio in folios:
        if folio.slug in folio_slugs_processed:
            folio.slug = f"{folio.slug}-"
            folio.save()
        folio_slugs_processed.append(folio.slug)


@public_router.get("/sandbox/start")
async def sandbox_start(session=Depends(get_db_session), filename: str = None, email: str = None):
    if email and (email == "undefined" or not email.startswith("anon+") or not email.endswith("@delving.com")):
        email = None

    sandbox_email = email or generate_anon_email()
    sandbox_user = User.get_by_email(session, sandbox_email, create_if_missing=True)

    # clean the username, strip anon- and last -<4 random numbers>
    clean_username = slugify(sandbox_email.split("@")[0]).replace("anon-", "")
    clean_username = sandbox_user.suggest_available_username(session, clean_username)
    sandbox_user.username = f"sb-{clean_username}"
    sandbox_user.save()

    user_dict = sandbox_user.dict()
    user_dict['quota_remaining'] = max(3 - len(sandbox_user.folios()), 0)

    if len(sandbox_user.folios()) > 2:
        return JSONResponse(status_code=HTTPStatus.TOO_MANY_REQUESTS, content={
            "detail": "Sandbox user quota limited to three workbooks.",
            "user": user_dict})

    policy = sandbox_user.generate_upload_policy(filename)
    return {"status": "ready_for_upload", "user": user_dict, "form": policy}


@public_router.post("/sandbox/create-folio")
async def create_sandbox_folio(user: dict,
                               left_wb_props: dict,
                               right_wb_props: Optional[dict] = None,
                               session=Depends(get_db_session)):

    sandbox_user = User.get_by_email(session, user["email"])
    user_dict = sandbox_user.dict()
    user_dict['quota_remaining'] = max(3 - len(sandbox_user.folios()), 0)

    if len(sandbox_user.folios()) >= 3:
        return JSONResponse(status_code=HTTPStatus.TOO_MANY_REQUESTS, content={
            "detail": "Sandbox user quota limited to three workbooks.",
            "user": user_dict})

    folio_name = left_wb_props["name"]
    folio = Folio.create_folio(session, sandbox_user, folio_name)
    folio.public = True

    if not right_wb_props:
        single_post = Post.create_pending_post(session, sandbox_user, filename=left_wb_props["name"], hash=left_wb_props["hash"])
        folio.claim_post(single_post)
        try_webhook_announce(sandbox_user.username, sandbox_user.email, "Sandbox: security scan")
        return {"status": "created", "folio": folio.dict(), "post": single_post.dict()}

    if left_wb_props and right_wb_props:
        left_post = Post.create_pending_post(session, sandbox_user, filename=left_wb_props["name"], hash=left_wb_props["hash"])
        folio.claim_post(left_post)

        right_post = Post.create_pending_post(session, sandbox_user, filename=right_wb_props["name"], hash=right_wb_props["hash"])
        folio.claim_post(right_post)

        delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, right_post.post_id)
        delta_status = delta.status
        try:
            delta.calculate_or_queue()
            try_webhook_announce(sandbox_user.username, sandbox_user.email, "Sandbox: new anonymous delta created")
        except Exception as e:
            delta_status = str(e)
        return {"status": "created", "folio": folio.dict(), "delta": delta.dict(), "delta_status": delta_status}


@router.get("/sandbox/claim-user")
async def claim_user(
        sandbox_user_email,
        user: User = Depends(get_delving_user),
        session=Depends(get_db_session)):

    user_to_claim = User.get_by_email(session, sandbox_user_email)

    if not user_to_claim:
        raise HTTPException(HTTPStatus.NOT_FOUND, "The sandbox user you tried to claim doesn't exist")

    claim_user_contents(session, user, user_to_claim)
    delete_claimed_user(session, user_to_claim)
    fix_user_conflicting_folios(session, user)

    try_webhook_announce(user.username, user.email, f"Claimed sandbox user {user_to_claim.email}")

    return JSONResponse(status_code=HTTPStatus.OK, content={"detail": "Sandbox user claimed."})


@public_router.get("/sandbox/scan/{folio_id}/post/{post_id}")
async def scan_post(
        allowed_folio: Folio = Depends(allowed_folio),
        post: Post = Depends(allowed_post),
        scan_depth: str = ScanDepth.SHALLOW.value,
        session=Depends(get_db_session)):

    if not allowed_folio:
        raise HTTPException(HTTPStatus.NOT_FOUND, "There was a problem fetching your file.")

    if not post:
        raise HTTPException(HTTPStatus.NOT_FOUND, "No post could be found for this file, or the file does not exist.")

    file_ext = Path(post.filename).suffix
    if file_ext not in SUPPORTED_FILE_EXTENSIONS:
        unsupported_ext = f"Currently only {SUPPORTED_FILE_EXTENSIONS} are currently supported, not '{file_ext}'."
        sentry_sdk.capture_message(f"Unsupported file extension ({file_ext}) for scan.", level="info")
        raise HTTPException(HTTPStatus.BAD_REQUEST, unsupported_ext)

    found_scan = WorkbookScanResult.get_by_file_hash(session, post.raw_hash)

    requested_depth = ScanDepth.from_str(scan_depth) or ScanDepth.SHALLOW
    deep_complete = found_scan and found_scan.status == ScanStatus.PII_COMPLETE.value
    shallow_complete = found_scan and found_scan.status == ScanStatus.SUMMARY_COMPLETE.value
    needs_scanning = (
        not found_scan
        or (requested_depth == ScanDepth.DEEP and not deep_complete)
        or (requested_depth == ScanDepth.SHALLOW and not shallow_complete and not deep_complete))

    up_to_date = not needs_scanning and not found_scan.is_obsolete()
    already_scanning = found_scan and found_scan.status == ScanStatus.QUEUED.value and not found_scan.is_stuck_processing()
    status_code = HTTPStatus.OK if up_to_date else HTTPStatus.ACCEPTED

    if not up_to_date and not already_scanning:
        found_scan = WorkbookScanResult.scan_or_queue_for_post(post, requested_depth)
    if found_scan and found_scan.scan:
        found_scan.scan['filename'] = found_scan.original_filename
    return JSONResponse(status_code=status_code, content={
        "folio": {"folio_id": allowed_folio.folio_id},
        "post": post.dict(exclude="sheets"),
        "scan": (found_scan and found_scan.scan) and {**found_scan.scan, "status": found_scan.status} or None,
        "scan_depth": scan_depth,
        "status": found_scan.status})
