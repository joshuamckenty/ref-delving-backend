import io
import math
import tempfile
from calendar import c
from copy import copy
from datetime import timedelta
from http import HTTPStatus
from os import environ
from typing import List, Optional, Union

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi_cache.decorator import cache
from google.api_core.exceptions import NotFound
from neo4j import Session
from starlette.responses import JSONResponse as StarletteJSONResponse

from api.controllers.depends import (allowed_delta, get_db_session,
                                     get_delving_guest_user, implicit_scheme)
from api.models import StringableEnum
from api.models.account import PAID_PLANS
from api.models.delta_record import (DELTA_NOT_FOUND_EXCEPTION_MESSAGE,
                                     DELTA_STATUS, DeltaNotReadyException,
                                     DeltaRecord)
from api.models.post import PostFileNotProcessedException
from api.models.user import User
from engine.delvewb import ENGINE_VERSION
from engine.literals import MIME_TYPE_XLSX

router = APIRouter(dependencies=[Depends(implicit_scheme)], tags=["delta"])
public_router = APIRouter(tags=["delta"])


class LOD_FILTER(StringableEnum):
    CONTEXT = "context"
    ONLY_CHANGES = "only_changes"
    FULL_SHEET = "full_sheet"
    ROWS_WITH_CHANGES = "rows_with_changes"


CHANGESET_FILTERS = {
    "lod": LOD_FILTER,
}

MIN_ROWS_PER_PAGE = 10
MAX_ROWS_PER_PAGE = 50


@public_router.get("/delta/engine/info")
@cache(expire=600)
async def engine_info():
    return {"engine_version": ENGINE_VERSION}


@public_router.get("/delta")
@public_router.get("/delta/{delta_id}")
@public_router.get("/delta/sharing/{sharing_slug}/{delta_id}")
@public_router.get("/posts/sharing/{sharing_slug}/{left_post_id}/delta/{right_post_id}")
@public_router.get("/posts/{left_post_id}/delta/{right_post_id}")
@public_router.get("/{username}/{folio_slug}/delta/{delta_id}")
@public_router.get("/{username}/{folio_slug}/delta/{left_post_id}/{right_post_id}")
async def fetch_delta(
    delta: DeltaRecord = Depends(allowed_delta),
    username: str = None,
    folio_slug: str = None,
    # filter: Optional[str] = None,
    # context_radius: int = Query(default=1, lte=5),
    session: Session = Depends(get_db_session),
):

    if not delta:
        raise HTTPException(HTTPStatus.NOT_FOUND, DELTA_NOT_FOUND_EXCEPTION_MESSAGE)

    if not username or not folio_slug:
        print("This delta endpoint is deprecated, please use /{username}/{folio_slug}/delta/{delta_id}")

    prev_status = None
    status_code = None
    status_message = None

    if delta.is_obsolete():
        prev_status = copy(delta.status)
        delta.maybe_attempt_computation()
        status_code = HTTPStatus.ACCEPTED
        status_message = f"Delta is being recomputed - engine version {delta.engine_version} => {ENGINE_VERSION}"
    elif delta.status == DELTA_STATUS.NEW.value or delta.engine_version == -1:
        delta.maybe_attempt_computation()
        status_code = HTTPStatus.CREATED
        status_message = "Delta is being computed for the first time"
    elif delta.status == DELTA_STATUS.TOO_BIG.value:
        status_code = HTTPStatus.REQUEST_ENTITY_TOO_LARGE
        status_message = "Delta is too big to be computed"
    elif delta.status == DELTA_STATUS.COMPLETE.value:
        status_code = HTTPStatus.OK
        status_message = "Delta is ready"
    else:
        status_code = HTTPStatus.ACCEPTED
        status_message = f"Delta is currently {delta.status}"

    payload = delta.dict()

    if 'changesets' in payload:
        del payload['changesets']

    return JSONResponse(
        status_code=status_code,
        content={**payload, "status_message": status_message, "prev_status": prev_status},
    )


@router.delete("/{username}/{folio_slug}/delta/{delta_id}")
async def delete_delta(
    delta: DeltaRecord = Depends(allowed_delta),
    username: str = None,
    folio_slug: str = None,
    session: Session = Depends(get_db_session),
):

    if not delta:
        raise HTTPException(HTTPStatus.NOT_FOUND, DELTA_NOT_FOUND_EXCEPTION_MESSAGE)

    delta.delete()

    return JSONResponse(
        status_code=HTTPStatus.OK,
        content={"detail": 'Delta was deleted successfully.'},
    )


@router.delete("/{username}/{folio_slug}/delta/{delta_id}/status_log")
async def purge_log(
    delta: DeltaRecord = Depends(allowed_delta),
    username: str = None,
    folio_slug: str = None,
    session: Session = Depends(get_db_session),
):

    if not delta:
        raise HTTPException(HTTPStatus.NOT_FOUND, DELTA_NOT_FOUND_EXCEPTION_MESSAGE)

    delta.purge_log()

    return JSONResponse(
        status_code=HTTPStatus.OK,
        content={"detail": 'Delta log was purged successfully.'},
    )


@public_router.get("/delta/{delta_id}/changeset")
@public_router.get("/delta/{delta_id}/changeset/{sheet_name}")
@public_router.get("/delta/sharing/{sharing_slug}/{delta_id}/changeset/{sheet_name}")
@public_router.get("/{username}/{folio_slug}/delta/{delta_id}/changeset/{sheet_name}")
@cache(expire=300)
async def fetch_delta_changeset_rows(
    sheet_name: str,
    delta: DeltaRecord = Depends(allowed_delta),
    username: Optional[str] = None,
    folio_slug: Optional[str] = None,
    page: int = Query(default=None, ge=1),
    rows: str = Query(default=None),
    start_row: int = Query(default=None, ge=1),
    rows_per_page: int = Query(default=None, ge=1),
    filters: str = None,
    summary: Optional[bool] = Query(default=False),
):

    if not sheet_name:
        raise HTTPException(HTTPStatus.BAD_REQUEST, "Sheet name is required")

    if not username or not folio_slug:
        print("This changeset endpoint is deprecated, please use /{username}/{folio_slug}/delta/{delta_id}/changesets/{sheet_name}")

    if rows is not None and (start_row or rows_per_page or page):
        raise HTTPException(
            status_code=HTTPStatus.BAD_REQUEST,
            detail="Cannot specify 'rows' with start_row/num_rows or page",
        )

    skipped_props = ["summaries", "changesets"]
    summary_node = next(
        (x for x in delta.summary["summaries"] if x.get("target", None) == sheet_name), None
    )

    if not summary_node:
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND,
            detail=f"Sheet summary for '{sheet_name}' not found in delta",
        )

    filters = parse_filters(filters)
    is_full_sheet = filters.get("lod", None) in [CHANGESET_FILTERS["lod"].FULL_SHEET, None]
    # JMC: full sheet is the default
    is_context = filters.get("lod", None) == CHANGESET_FILTERS["lod"].CONTEXT
    is_only_changes = filters.get("lod", None) == CHANGESET_FILTERS["lod"].ONLY_CHANGES

    response = {x: delta.summary[x] for x in delta.summary if x not in skipped_props}
    response.update(summary_node)
    response["engine_version"] = delta.engine_version
    response["sheet_name"] = sheet_name
    response["rows"] = {}
    response["cols"] = {}
    del response["context_rows"]
    del response["context_cols"]

    left_sheet_props = next(
        (x for x in delta.left_post.sheet_properties if x.get("target", None) == sheet_name), {}
    )

    right_sheet_props = next(
        (x for x in delta.right_post.sheet_properties if x.get("target", None) == sheet_name), {}
    )

    response["post_metadata"] = {
        "left": {
            "post_id": delta.left_post.post_id,
            "filename": delta.left_post.filename,
            "file_status": delta.left_post.file_status,
            "username": delta.left_post.username,
            "sheet_properties": left_sheet_props,
        },
        "right": {
            "post_id": delta.right_post.post_id,
            "filename": delta.left_post.filename,
            "file_status": delta.left_post.file_status,
            "username": delta.right_post.username,
            "sheet_properties": right_sheet_props,
        },
    }
    response["summary"] = summary_node["summary"]
    response["action"] = summary_node["action"]

    changed_rows = []
    context_rows = []
    known_rows = []

    changed_cols = []
    context_cols = []
    known_cols = []

    if summary_node:
        # TODO: Fix this discrepancy in the delta model so we don't have to transform it here.
        # delta.summary should go away and we incude just a sparse set of useful information.
        changed_rows = summary_node["rows"]
        changed_cols = summary_node["cols"]

        context_rows = summary_node["context_rows"]
        context_cols = summary_node["context_cols"]

    if is_full_sheet and response["action"] != "unchanged":
        # FIXME: was context_rows = list(range(1, response["post_metadata"]["right"]["sheet_properties"]["row_count"] + 1))
        # But it doesn't work on sheets with trailing empty rows. (eg. Sales forecast v2-v3)
        # quick fix untill we embed it in posts and do a miogration
        if response.get("max_rows"):
            context_rows = list(range(1, response["max_rows"] + 1))
        else:
            sheet_props = response["post_metadata"]["right"].get("sheet_properties", {})
            row_count = sheet_props and sheet_props.get("row_count") or 0
            context_rows = list(range(1, row_count + 1))
        context_cols += list(left_sheet_props.get("columns", {}).keys()) + list(
            right_sheet_props.get("columns", {}).keys()
        )

    # keep the same sheet dimensions for both context and only_changes, so we don't need a condition here
    known_rows = sorted(list(set(changed_rows + context_rows)))
    known_cols = list(set(changed_cols + context_cols))
    response["rows"]["known"] = known_rows
    response["cols"]["known"] = known_cols

    response["rows"]["changes"] = sorted(list(set(changed_rows)))
    response["rows"]["context"] = sorted(list(set(context_rows)))

    response["cols"]["changes"] = list(set(changed_cols))
    response["cols"]["context"] = list(set(context_cols))

    last_row = max(known_rows) if known_rows else 0

    if summary:
        return response

    response_page, rows_to_return = paginate_rows(
        page, rows, start_row, rows_per_page, known_rows, known_cols, last_row
    )

    # only get cells for changed sheets. we can get the status from the summaries.
    if response["action"] in ["unchanged", "renamed"]:
        response["changes"] = {}
        response["context"] = {}
        response["row_changes"] = {}
    else:
        cells = delta.load_changeset_cells(sheet_name, rows_to_return)
        response["changes"] = cells["changes"]
        if is_only_changes:
            response["context"] = {}
        else:
            response["context"] = cells["context"]
        response["row_changes"] = delta.fetch_row_changes_for_sheet(sheet_name)

    response["page"] = response_page
    return StarletteJSONResponse(content=response)


@router.get("/task/delta")
def task_calc_delta(delta_id: str, session=Depends(get_db_session)):
    delta = DeltaRecord.get_by(session, delta_id=delta_id)

    if not delta:
        # tell sentry please -ccm
        print(f"calculate_delta_task_returned 404!{delta_id}")
        raise HTTPException(status_code=404)
    try:
        print(f"Going to calculate delta for {delta.delta_id}...")
        delta.calculate()
    except PostFileNotProcessedException:
        raise HTTPException(status_code=409)
    except Exception as e:
        print("Failed to calculate delta", e)
        raise e
    print("Delta calculation complete.")
    return {"delta_id": delta.delta_id, "status": delta.status}


@public_router.get('/delta/{delta_id}/change-report/retrieve.xlsx')
async def retrieve_change_report(delta: DeltaRecord = Depends(allowed_delta), session: Session = Depends(get_db_session)):
    if environ["ENVIRONMENT"] == "production":
        raise Exception("Naughty cowboy!")
    file_bytes = None
    try:
        with tempfile.TemporaryDirectory() as tmpdirname:
            file_path = delta.fetch_report_file(tmpdirname)
            with open(file_path, 'rb') as f:
                file_bytes = f.read()
        return StreamingResponse(io.BytesIO(file_bytes),
                                 media_type=MIME_TYPE_XLSX,
                                 headers={'Content-Disposition': 'attachment; filename="change-report.xlsx"'})
    except NotFound as e:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="A change report could not be found for this delta.")


@public_router.get('/folio/{folio_id}/delta/{delta_id}/change-report/redirect.xlsx')
async def redirect_to_change_report(delta=Depends(allowed_delta), user: Optional[User] = Depends(get_delving_guest_user),):
    print(f"User active plans {user.active_plans}")
    if not any([x.plan_type in PAID_PLANS for x in user.active_plans]):
        return JSONResponse(status_code=HTTPStatus.FORBIDDEN, content={"message": "Your current plan does not support downloading change reports."})

    if environ["ENVIRONMENT"] == "development":
        return {"url": f"/api/proxy/delta/{delta.delta_id}/change-report/retrieve.xlsx"}
    url = ""
    try:
        url = delta.generate_signed_url()
    except DeltaNotReadyException as e:
        return JSONResponse(status_code=HTTPStatus.ACCEPTED, content={
            "message": str(e), "status": delta.status, "delta_id": delta.delta_id
        })
    except NotFound as e:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="A change report could not be found for this delta.")
    return {"url": url}


def paginate_rows(page, rows, start_row, rows_per_page, known_rows, known_cols, last_row):

    if len(known_rows) == 0 or len(known_cols) == 0:
        return {
            "prev": None,
            "curr": 1,
            "next": None,
            "last": 1,
            "start_row": 1,
            "next_row": None,
            "last_row": 1,
            "rows_per_page": 1,
            "rows_in_page": [],
        }, []

    if page is None and start_row is None:
        page = 1
    response_page = {}
    rows_in_page = []
    if rows == "all":
        rows_in_page = known_rows
        response_page = {
            "prev": None,
            "curr": 1,
            "last_row": last_row,
            "next_row": None,
            "rows_per_page": len(known_rows),
            "rows_in_page": rows_in_page,
        }
    elif rows is not None:
        # handle complicated rows= stuff. Split by , capture ranges by - and convert to ints, or ints
        def parse_range(r):
            if "-" in r:
                l, u = r.split("-")
                return range(int(l), int(u) + 1)
            return range(int(r), int(r) + 1)

        row_sets = rows.split(",")
        row_sets = [row_sets] if isinstance(row_sets, str) else row_sets
        row_ranges = [parse_range(x) for x in row_sets]
        rows_in_page = [int(k) for k in known_rows for r in row_ranges if k in r]
        # get last row in rows, if it is less than known_rows[-1], get index of rows[-1] in known_rows and add 1
        if not rows_in_page:
            raise HTTPException(
                status_code=HTTPStatus.BAD_REQUEST,
                detail=f"No rows found for requested range: {rows}",
            )

        next_row = (
            known_rows[known_rows.index(rows_in_page[-1]) + 1]
            if (rows_in_page and rows_in_page[-1] < known_rows[-1])
            else None
        )
        response_page = {
            "row_ranges": rows,
            "last_row": last_row,
            "next_row": next_row,
            "rows_per_page": len(rows_in_page),
            "rows_in_page": rows_in_page,
        }
    else:
        cols_count = len(known_cols)
        calculated_page_size = max(
            MIN_ROWS_PER_PAGE, math.floor(MAX_ROWS_PER_PAGE / max(1, math.ceil(cols_count / 10)))
        )
        #                                                                                ^ prevent / 0 error
        rows_per_page = rows_per_page or calculated_page_size

        if start_row:
            closest_start_row = next((x for x in known_rows if x >= start_row), None)
            if closest_start_row is None:
                raise HTTPException(
                    status_code=HTTPStatus.BAD_REQUEST,
                    detail=f"No rows found for requested start_row: {start_row}",
                )

            start = known_rows.index(closest_start_row)
            end = start + rows_per_page
            rows_in_page = known_rows[start:end]
            next_row = next((x for x in known_rows if x > rows_in_page[-1]), None)
            response_page = {
                "start_row": start_row,
                "last_row": last_row,
                "next_row": next_row,
                "rows_per_page": rows_per_page,
                "rows_in_page": rows_in_page,
            }

        elif page:
            req_page = page or 1
            chunked_rows = chunk_rows(known_rows, rows_per_page)
            page_in_range = req_page <= len(chunked_rows)
            has_next_page = req_page < len(chunked_rows)
            if not page_in_range:
                raise HTTPException(
                    status_code=HTTPStatus.BAD_REQUEST, detail=f"Page {page} is out of range"
                )
            rows_in_page = chunked_rows[req_page - 1]
            next_page = req_page + 1 if has_next_page else None
            next_row = chunked_rows[next_page - 1][0] if has_next_page else None
            response_page = {
                "prev": req_page - 1 if req_page > 1 else None,
                "curr": req_page,
                "next": next_page,
                "last": len(chunked_rows),
                "start_row": rows_in_page[0],
                "next_row": next_row,
                "last_row": last_row,
                "rows_per_page": rows_per_page,
                "rows_in_page": rows_in_page,
            }

    return response_page, rows_in_page


def chunk_rows(rows, rows_per_page):
    chunked_rows = [rows[i: i + rows_per_page] for i in range(0, len(rows), rows_per_page)]
    chunked_rows = sorted(chunked_rows, key=lambda x: x[0] if x else 0)
    return chunked_rows


def parse_filters(filters: str):
    if not filters:
        return {}
    filters = filters.split(";")
    filters = [filters] if isinstance(filters, str) else filters
    filter_obj = {}
    for fil in filters:
        if len(fil.split(":")) != 2:
            raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=f"Invalid filter: {fil}")
        key, _value = fil.split(":")
        # TODO: This is a hack for rows with changes, it is ugly (-B)
        if key == "lod" and _value == "rows_with_changes":
            _value = "full_sheet"
        value = CHANGESET_FILTERS[key].from_str(_value)
        # TODO: comma-separated values for arrays of strings
        if key not in CHANGESET_FILTERS:
            raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=f"Invalid filter: {key}")
        if value not in CHANGESET_FILTERS[key].ALL():
            raise HTTPException(
                status_code=HTTPStatus.BAD_REQUEST,
                detail=f"Invalid filter value for {key}: {_value}",
            )
        filter_obj[key] = value
    return filter_obj
