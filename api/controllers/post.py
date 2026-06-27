import io
import tempfile
import traceback
from http import HTTPStatus
from os import environ
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi_cache.decorator import cache
from google.api_core.exceptions import NotFound
from neo4j import Session

from api.controllers.depends import (allowed_post, get_db_session,
                                     implicit_scheme, permitted_folio)
from api.models.folio import Folio
from api.models.scan import WorkbookScanResult
from engine.literals import SUPPORTED_FILE_EXTENSIONS

from ..auth import get_auth0_guest_sdk
from ..models.post import (MIME_TYPE_XLSX, FileStatus, Post,
                           PostFileNotProcessedException)

router = APIRouter(dependencies=[Depends(implicit_scheme)], tags=["post"])
public_router = APIRouter(tags=["post"], dependencies=[Depends(get_auth0_guest_sdk().implicit_scheme)])
# JMC: WATCH THIS ONE! MIGHT INTRODUCE BUGS IN TESTING MOCKED AUTH (due to resolution of the sdk during import)


@public_router.get('/post/{post_id}/retrieve.xlsx')
async def retrieve_post(post_id: str, session: Session = Depends(get_db_session), background_task: BackgroundTasks = Depends(BackgroundTasks())):
    if environ["ENVIRONMENT"] == "production":
        raise Exception("Naughty cowboy!")
    post: Post = Post.get_by(session, post_id=post_id)
    file_bytes = None
    with tempfile.TemporaryDirectory() as tmpdirname:
        file_path = post.fetch_processed_file(tmpdirname)
        with open(file_path, 'rb') as f:
            file_bytes = f.read()
    return StreamingResponse(io.BytesIO(file_bytes),
                             media_type=MIME_TYPE_XLSX,
                             headers={'Content-Disposition': f'attachment; filename="{post.filename}"'})


@public_router.get('/folio/{folio_id}/{post_id}/direct.xlsx')
async def stream_blob_to_excel(
        folio: Optional[Folio] = Depends(permitted_folio),
        post: Post = Depends(allowed_post)):
    def stream_processed_post_file():
        with tempfile.TemporaryDirectory() as tmpdirname:
            file_path = post.fetch_processed_file(tmpdirname)
            with open(file_path, 'rb') as f:
                for line in f:
                    yield line
    return StreamingResponse(stream_processed_post_file())


@public_router.get('/folio/{folio_id}/post/{post_id}/redirect.xlsx')
@public_router.get('/{username}/review/{sharing_slug}/post/{post_id}/redirect.xlsx')
@cache(expire=3600)
async def redirect_to_post(post: Post = Depends(allowed_post),
                           subtype: Optional[str] = "original"):
    if environ["ENVIRONMENT"] == "development":
        return {"url": f"/api/proxy/post/{post.post_id}/retrieve.xlsx"}
    url = ""
    try:
        url = post.generate_file_download_url(subtype)
    except PostFileNotProcessedException:
        raise HTTPException(status_code=HTTPStatus.CONFLICT)
    return {"url": url}


@public_router.get('/folio/{folio_id}/post/{post_id}')
@public_router.get('/{username}/review/{sharing_slug}/post/{post_id}')
@cache(expire=3)
async def get_post(post: Post = Depends(allowed_post),
                   permitted_folio: Optional[Folio] = Depends(permitted_folio)):
    try:
        owning_folio_rel = [fp for fp in permitted_folio.posts_rels if fp.object.post_id == post.post_id][0]
        post_in_folio = post.dict(by_alias=True)
        post_in_folio.update(owning_folio_rel.dict(by_alias=True))
        return post_in_folio
    except IndexError:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND)


@router.get("/task/process-post/hash/{hash}")  # DEPRECATED ENDPOINT -ccm
@router.get("/task/queue-posts-processing/hash/{hash}")  # IMPROVED NAME -ccm
def task_process_post_hash(hash: str, session=Depends(get_db_session)):
    '''
    Finds all the posts with the matching hash and queues them for processing.
    Processing is idempotent, so duplicate starts are not a problem.
    '''
    posts = Post.get_all_by(session, hash=hash)
    for post in posts:
        if environ.get("QUEUES_AVAILABLE", "False") == "True":  # JMC PRAGMA
            post.queue_file_processing()
        else:
            post.process_raw_file()
    return [{"post_id": post.post_id, "status": post.file_status} for post in posts]


@router.get("/task/process-post")
def task_process_post_id(post_id: str, session=Depends(get_db_session)):
    '''
    Endpoint for the worker nodes to actually do the post processing.
    '''
    post = Post.get_by(session, post_id=post_id)
    if not post:
        raise HTTPException(status_code=404)
    if post.file_status == FileStatus.UPLOAD_PENDING.value:
        post.process_raw_file()
    return {"post_id": post.post_id, "status": post.file_status}


@router.get("/task/scan/post/{post_id}")
@router.get("/task/scan/file-hash/{file_hash}")
async def scan_file_task(
        post_id: Optional[str] = None,
        file_hash: Optional[str] = None,
        session=Depends(get_db_session)):

    post = None
    if file_hash:
        post = next(iter(Post.get_all_by(session, hash=file_hash)), None)
    elif post_id:
        post = Post.get_by(session, post_id=post_id)
    else:
        print("Scan task called without a post_id or a file_hash.")
        raise HTTPException(HTTPStatus.BAD_REQUEST)
    if not post:
        print("Scan task called with a post_id or a file_hash that doesn't exist.")
        raise HTTPException(HTTPStatus.NOT_FOUND)
    if Path(post.filename).suffix not in SUPPORTED_FILE_EXTENSIONS:
        print(f"Scan task attempted for an unsupported file type (got {Path(post.filename).suffix}, expected {SUPPORTED_FILE_EXTENSIONS}).")
        raise HTTPException(HTTPStatus.BAD_REQUEST)

    found_scan = WorkbookScanResult.get_by_file_hash(session, post.raw_hash)
    if found_scan and not found_scan.is_obsolete():
        return JSONResponse(status_code=HTTPStatus.OK, content={"status": "complete", "detail": "This file has already been scanned."})

    try:
        WorkbookScanResult.fetch_and_scan_file_for_post(post)

    except NotFound as e:
        print("Post doesn't seem to have a file!", e)
        return JSONResponse(status_code=HTTPStatus.NOT_FOUND, content={"status": "error", "detail": str(e)})

    except Exception as e:
        print("Post scanning failed calling WorkbookScanResult.fetch_and_scan_file_for_post(post):", e,
              f"post_id: {post.post_id}, raw_hash: {post.raw_hash}")
        print(traceback.format_exc())
        # raise e  -- JMC: Stop retrying failed scans

    return JSONResponse(status_code=HTTPStatus.OK, content={"status": "complete", "detail": "The file was scanned successfully."})
