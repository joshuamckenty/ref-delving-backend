import datetime
from http import HTTPStatus
from os import environ
from typing import Dict, List, Optional

from fastapi import (APIRouter, BackgroundTasks, Body, Depends, File,
                     HTTPException, Response, UploadFile)
from fastapi.responses import JSONResponse
from fastapi_cache.decorator import cache
from neo4j import Session

from api.comms import send_new_version_email
from api.controllers.depends import (allowed_folio, allowed_post,
                                     get_db_session, get_delving_guest_user,
                                     get_delving_user, implicit_scheme,
                                     owned_folio, owned_post, permitted_folio,
                                     shared_folio, target_user)
from api.models import utc_now_str
from api.models.collaborator import COLLABORATOR_STATUS
from api.models.user import ROLES, User
from api.utils import heaptrack

from ..auth import get_auth0_sdk
from ..models.folio import (PERMISSIONS, Folio, InvalidArgumentException,
                            NameException, NotFoundException)
from ..models.post import (POST_STATUS_ACCEPTED, POST_STATUS_ARCHIVED,
                           POST_STATUS_PENDING, FileStatus, Post)

router = APIRouter(dependencies=[Depends(implicit_scheme)], tags=["folio"])
public_router = APIRouter(tags=["folio"])


@public_router.get("/folio/id/{folio_id}")
@public_router.get("/{username}/{folio_slug}")
@cache(expire=5, namespace="folio")
async def get_folio_by_id_or_slug(
    user: Optional[User] = Depends(get_delving_guest_user),
    folio: Folio = Depends(allowed_folio)
):
    if not folio:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND)

    for post in folio.posts:
        if post.file_status == FileStatus.UPLOAD_PENDING:
            if environ.get("QUEUES_AVAILABLE", "False") == "True":  # JMC PRAGMA
                post.queue_file_processing()
            else:
                post.process_raw_file()

    if user:
        heaptrack("folio-view", user.email)

    return folio.dict_with_role_and_permissions_for_user(user, by_alias=True)


@public_router.get("/{username}/review/{sharing_slug}")
async def get_folio_by_secret_link(
    user: Optional[User] = Depends(get_delving_guest_user),
    folio: Folio = Depends(shared_folio)
):
    if not folio:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND)
    return folio.dict_with_role_and_permissions_for_user(
        user, by_alias=True, via_secret_link=True)


@router.post("/folio/{folio_id}/reorder")
async def reorder_folio(
        from_pos: Optional[int] = -1,
        to_pos: Optional[int] = -1,
        post_ids: Optional[str] = "",
        owned_folio: Folio = Depends(owned_folio)
):
    if not owned_folio:
        # folio is not owned by current user
        return
    if from_pos > 0 and to_pos > 0:
        owned_folio.move_post(from_pos, to_pos)
        return owned_folio.dict(by_alias=True)
    elif post_ids:
        owned_folio.reorder_posts(post_ids.split(","))
        return owned_folio.dict(by_alias=True)


@router.post("/folio/{folio_id}/upload")
async def upload_into_folio(
    files_metadata: list,
    background_tasks: BackgroundTasks,
    allowed_folio: Folio = Depends(allowed_folio),
    user: User = Depends(get_delving_guest_user),
    session: Session = Depends(get_db_session)
):
    if not allowed_folio.user_has_permission(user, PERMISSIONS.ADD) and not allowed_folio.user_has_permission(user, PERMISSIONS.PROPOSE):
        raise HTTPException(status_code=HTTPStatus.FORBIDDEN)

    for file_metadata in files_metadata:
        post = Post.create_pending_post(session, user, file_metadata["name"], file_metadata["hash"])

        if allowed_folio.user_has_permission(user, PERMISSIONS.ADD):
            allowed_folio.claim_post(post)
        else:
            allowed_folio.claim_post(post, POST_STATUS_PENDING)

        allowed_folio.add_message_to_post(post, file_metadata["message"]) if file_metadata["message"] else None

    heaptrack("upload-started", user.email)
    policy = user.generate_upload_policy(files_metadata[0]["name"])
    recipients = [x.email for x in allowed_folio.get_collaborators(
        status=COLLABORATOR_STATUS.ACCEPTED)]
    recipients.append(allowed_folio.owner_rel.subject.email)
    if user.email in recipients:
        recipients.remove(user.email)
    background_tasks.add_task(send_new_version_email,
                              user.username,
                              allowed_folio.name,
                              utc_now_str(),
                              F"{environ['APP_BASE_URL']}{allowed_folio.url}",
                              F"{environ['APP_BASE_URL']}/settings/profile",
                              recipients)

    return {"status": "ready to upload created",
            "folio": allowed_folio.dict(
                by_alias=True,
                exclude={"posts": True, "pending_posts": True}),
            "form": policy}


@router.put("/folio/updated_post")
async def put_to_somewhere(
    files: List[UploadFile] = File(...),
    descriptions: List[str] = [""],
    user: User = Depends(get_delving_user),
    session=Depends(get_db_session),
    targeted_folio: Optional[Folio] = Depends(permitted_folio)
):
    if targeted_folio and not targeted_folio.user_has_permission(user, PERMISSIONS.ADD):
        raise HTTPException(status_code=HTTPStatus.FORBIDDEN)

    heaptrack("upload-started", user.email)
    post = None
    if len(files) > 1:
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, details="Multiple file upload not yet supported")
    for (file, description) in zip(files, descriptions):
        post = Post.create_post_from_file(session, file.file, file.filename, user)
        if targeted_folio:
            targeted_folio.claim_post(post)
        else:
            targeted_folio = Folio.create_folio(session, user, file.filename)
            targeted_folio.claim_post(post)
        targeted_folio.add_message_to_post(post, description)
        targeted_folio.load()

    return {
        "status": "post created",
        "folio": targeted_folio.dict(by_alias=True),
        "post": post.dict(by_alias=True)
    }


@router.put("/folio/{folio_slug}")
async def put_to_folio(
    files: List[UploadFile] = File(...),
    allowed_folio: Folio = Depends(allowed_folio),
    user: User = Depends(get_delving_user),
    session=Depends(get_db_session)
):
    if not allowed_folio.user_has_permission(user, PERMISSIONS.ADD):
        raise HTTPException(status_code=HTTPStatus.FORBIDDEN)
    heaptrack("upload-started", user.email)
    for file in files:
        post = Post.create_post_from_file(session, file.file, file.filename, user)
        allowed_folio.claim_post(post)
    return {
        "status": "post created",
        "folio": allowed_folio.dict(by_alias=True),
        "post": post.dict(by_alias=True)
    }


@router.patch("/folio/{folio_id}")
async def patch_to_folio(
    public: Optional[bool] = None,
    new_name: Optional[str] = None,
    generate_sharing_slug: Optional[bool] = False,
    owned_folio: Folio = Depends(owned_folio)
):
    if (generate_sharing_slug):
        owned_folio.generate_sharing_slug()
        owned_folio.save()
        return {"status": "Folio sharing link generated", "folio": owned_folio.dict(by_alias=True)}

    if (new_name is not None):
        if (len(new_name) == 0):
            return JSONResponse(status_code=HTTPStatus.BAD_REQUEST, content={"message": "New folio name cannot be empty."})
        try:
            owned_folio.rename(new_name)
            return {"status": "Folio renamed", "folio": owned_folio.dict(by_alias=True)}
        except NameException as e:
            return JSONResponse(status_code=HTTPStatus.CONFLICT, content={"message": f"{e}"})

    if (public is not None):
        owned_folio.public = public
        owned_folio.save()
        return {"status": "Folio public visibility set.", "folio": owned_folio.dict(by_alias=True)}


@router.delete("/folio/{folio_id}", status_code=HTTPStatus.NO_CONTENT, response_class=Response)
async def delete_folio(
    response: Response,
    folio: Folio = Depends(permitted_folio),
    user: User = Depends(get_delving_user)
):
    # this should be using user_has_permissions, but will break post deleting.
    # to be fixed in https://www.pivotaltracker.com/story/show/182614942
    # if folio.user_has_permission(user.user_id, PERMISSIONS.DELETE):

    if not folio:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND)

    if not user:
        raise HTTPException(status_code=HTTPStatus.UNAUTHORIZED)

    if folio.user_id == user.user_id:
        deletion_timestamp = datetime.datetime.now().isoformat()
        folio.slug += f"__deleted__{deletion_timestamp}"
        folio.delete(timestamp=deletion_timestamp)
        return
    response.status_code = HTTPStatus.FORBIDDEN


@router.delete("/folio/{folio_id}/post/{post_id}", status_code=HTTPStatus.NO_CONTENT, response_class=Response)
async def remove_post(
    response: Response,
    post_id: str,
    folio: Folio = Depends(allowed_folio),
    owned_folio: Folio = Depends(owned_folio),
    owned_post: Post = Depends(owned_post)
):
    try:
        if owned_folio:
            folio.remove_post(post_id)
            return Response(status_code=HTTPStatus.NO_CONTENT)

        if owned_post:
            folio.remove_post(post_id)
            return Response(status_code=HTTPStatus.NO_CONTENT)
    except:  # noqa
        return Response(status_code=HTTPStatus.FORBIDDEN)

    return Response(status_code=HTTPStatus.FORBIDDEN)


@router.get("/folio/id/{folio_id}/collaborators")
@cache(expire=10)
async def get_folio_collaborators(
    status: Optional[str] = None,
    folio: Folio = Depends(allowed_folio),
):
    try:
        status_enum = COLLABORATOR_STATUS.from_str(status)
        if status and status_enum not in COLLABORATOR_STATUS.ALL():
            return JSONResponse(status_code=HTTPStatus.BAD_REQUEST,
                                content={"message": "Invalid status", "body": f"Status '{status}' is not a valid status."})
        collaborators = [c.dict() for c in folio.get_collaborators(status_enum)]
    except NotFoundException:
        raise JSONResponse(status_code=HTTPStatus.NOT_FOUND, content={"message": ""})
    return JSONResponse(status_code=HTTPStatus.OK,
                        content={"folio_id": folio.folio_id,
                                 "collaborators": collaborators
                                 })


@router.get("/folio/id/{folio_id}/collaborators/{email}")
@cache(expire=10)
async def get_folio_collaborator(
    user: User = Depends(get_delving_user),
    target_user: Optional[User] = Depends(target_user),
    folio: Folio = Depends(permitted_folio)
):
    try:
        collaborator = folio.get_collaborator(target_user)

    except NotFoundException:
        return JSONResponse(status_code=HTTPStatus.NOT_FOUND, content={"message": "Collaborator not found."})
    except Exception as e:
        return JSONResponse(status_code=HTTPStatus.INTERNAL_SERVER_ERROR, content={"message": str(e)})

    return JSONResponse(status_code=HTTPStatus.OK,
                        content={"folio_id": folio.folio_id,
                                 "collaborator": collaborator.dict()
                                 })


@router.patch("/folio/id/{folio_id}/collaborators/{email}")
async def update_folio_collaborator_role(
    user: User = Depends(get_delving_user),
    target_user: Optional[User] = Depends(target_user),
    folio: Folio = Depends(owned_folio),
    data: Dict = Body(...)
):
    try:
        role = ROLES.from_str(data["role"]) if "role" in data else None
        if role is None:
            return JSONResponse(status_code=HTTPStatus.BAD_REQUEST,
                                content={"message": "Invalid request body", "body": f"Role '{role}' is not a valid role."})
        collaborator = folio.update_collaborator_role(target_user, role=role)
    except InvalidArgumentException:
        return JSONResponse(status_code=HTTPStatus.BAD_REQUEST,
                            content={"message": "Invalid request body", "body": data})
    except NotFoundException:
        return JSONResponse(status_code=HTTPStatus.NOT_FOUND,
                            content={"message": f"Collaborator with email '{target_user.email}' not found"})
    except Exception as e:
        return JSONResponse(status_code=HTTPStatus.INTERNAL_SERVER_ERROR, content={"message": str(e)})

    return JSONResponse(status_code=HTTPStatus.OK, content={
        "folio_id": folio.folio_id,
        "collaborator": collaborator.dict()
    })


@router.delete("/folio/id/{folio_id}/collaborators/{email}")
async def delete_collaborator_from_folio(
    user: User = Depends(get_delving_user),
    target_user: Optional[User] = Depends(target_user),
    folio: Folio = Depends(allowed_folio),
):
    if folio.user_has_permission(user, PERMISSIONS.SHARE) or user.user_id == target_user.user_id:
        try:
            folio.remove_collaborator(target_user)
        except NotFoundException:
            # Already deleted or not found
            return Response(status_code=HTTPStatus.NO_CONTENT, content=None)
        except InvalidArgumentException:
            return JSONResponse(status_code=HTTPStatus.BAD_REQUEST,
                                content={"message": "Invalid email address '{email}'"})
        return Response(status_code=HTTPStatus.NO_CONTENT, content=None)
    return JSONResponse(status_code=HTTPStatus.BAD_REQUEST, content={"message": "Not permitted"})


@router.patch("/folio/{folio_id}/post/{post_id}/message")
async def patch_post_to_add_message(
    user: User = Depends(get_delving_user),
    folio: Folio = Depends(allowed_folio),
    post: Post = Depends(allowed_post),
    data: Dict = Body(...)
):
    message = data["message"] if "message" in data else None
    folio.add_message_to_post(post, message)
    return JSONResponse(status_code=HTTPStatus.OK, content={"status": "Message updated.", "message": message})


@router.patch("/folio/{folio_id}/post/{post_id}/status")
async def patch_post_to_change_status(
    user: User = Depends(get_delving_user),
    folio: Folio = Depends(allowed_folio),
    post: Post = Depends(allowed_post),
    data: Dict = Body(...)
):
    status = data["status"] if "status" in data else None
    if status not in [POST_STATUS_PENDING, POST_STATUS_ACCEPTED, POST_STATUS_ARCHIVED]:
        return JSONResponse(status_code=HTTPStatus.BAD_REQUEST, content={"message": f"'{status}' is not a valid post status."})
    folio.update_post_status(post, status)
    return JSONResponse(status_code=HTTPStatus.OK, content={"message": "Status updated.", "status": status})
