import datetime
import pathlib
import uuid
from functools import cached_property
from typing import TYPE_CHECKING, List, Optional

import bleach
from pydantic import Field
from slugify import slugify

from api.comms import webhook_announce
from api.models import PERMISSIONS, get_graph_client, gravatar_url
from api.models.audit import AuditLogEntry
from api.models.base import GraphModel
from api.models.collaborator import (COLLABORATOR_STATUS, Collaborator,
                                     CollaboratorInboundEdge)
from api.models.comment import AboutEdge, Comment, UserEdge
from api.models.edges import ClaimedInboundEdge, OwnerInboundEdge
from api.models.exceptions import (EmailException, InvalidArgumentException,
                                   NameException, NotFoundException,
                                   StatusException)
from api.models.post import (POST_STATUS_ACCEPTED, POST_STATUS_ARCHIVED,
                             POST_STATUS_PENDING, FolioPost, FolioPostEdge,
                             Post)
from api.models.user import ROLES, User

if TYPE_CHECKING:
    from api.models.post import Post  # noqa


PROVENANCE_UPLOAD = "upload"
PROVENANCE_GENERATED = "generated"
PROVENANCE_COPIED = "copied"


def sort_pos_to_int(post):
    return int(post.pos) if hasattr(post, 'pos') and post.pos is not None else -1


def sort_date_added(post):
    return float(post.date_added)


def folio_name_from_filename(filename):
    stem = pathlib.Path(filename).stem
    return stem


def get_next_folio_id(user):
    return f"folio{str(uuid.uuid1())}".replace("-", "_")


class Folio(GraphModel):
    __base_label__ = "folio"
    __pk_field__ = "folio_id"
    __included__ = ['owner_username', 'owner_picture', 'url', 'posts', 'pending_posts', 'sharing_url', 'collaborators']

    folio_id: Optional[str] = None
    user_id: Optional[str] = Field(alias='owner')
    name: Optional[str] = None
    slug: Optional[str] = None
    sharing_slug: Optional[str] = None
    marked_for_deletion: Optional[str] = None
    public: bool = False
    owner_rel: Optional[ClaimedInboundEdge] = Field(exclude=True, repr=False)
    # FYI sorting on string fields doesn't do what we want.
    posts_rels: Optional[List[FolioPostEdge]] = Field(default=[], exclude=True, repr=False, sort_prop='pos')
    # better to make pos an integer and support that in the base model.
    # leaving this in because fixing the tests it relies on is more work than I want to do today. (see sort_pos_to_int for the workaround)
    collaborator_rels: Optional[List[CollaboratorInboundEdge]] = Field(default=[], exclude=True, repr=False)

    class Config:
        allow_population_by_field_name = True
        arbitrary_types_allowed = True
        keep_untouched = (cached_property, )
        use_enum_values = True

    @property
    def post_objs(self):
        posts = [x.object for x in self.posts_rels]
        posts.sort(key=sort_pos_to_int)
        return posts

    @property
    def posts(self) -> List[FolioPost]:
        # show only the accepted posts.
        # WIP: maybe rename to accepted posts? -ccm
        posts = []
        for rel in self.posts_rels:
            params = rel.object.dict(by_alias=True)
            params.update(rel.dict(by_alias=True))
            if "status" in params and params["status"] != POST_STATUS_ACCEPTED:
                continue
            posts.append(FolioPost(session=self._session, **params))
        posts.sort(key=sort_pos_to_int)
        return posts

    @property
    def pending_posts(self):
        pending_posts = []
        for rel in self.posts_rels:
            if hasattr(rel, "status") and rel.status != POST_STATUS_PENDING:
                continue
            params = rel.object.dict(by_alias=True)
            params.update(rel.dict(by_alias=True))
            pending_posts.append(FolioPost(session=self._session, **params))
        pending_posts.sort(key=sort_date_added)
        return pending_posts

    @property
    def owner_username(self):
        return self.owner_rel and self.owner_rel.subject.username or None

    @property
    def owner_picture(self):
        return self.owner_rel and gravatar_url(self.owner_rel.subject.email) or None

    # @cached_property
    # def collaborators(self) -> List[Collaborator]:
    #     return self._get_collaborators()

    @property
    def url(self):
        return f"/{self.owner_username}/{self.slug}"

    @property
    def sharing_url(self):
        if not self.sharing_slug:
            return None
        return f"/{self.owner_username}/review/{self.sharing_slug}"

    @classmethod
    def make_unique(cls, session, user_id, candidate_name):
        suffix = 0
        name_is_unique = False
        while (not name_is_unique):
            candidate_slug = slugify(
                suffix > 0 and F"{candidate_name}-{suffix}" or candidate_name)
            other_folio = cls.get_from_slug(session, candidate_slug, user_id)
            if (not other_folio):
                name_is_unique = True
            else:
                suffix += 1
        return suffix > 0 and F"{candidate_name}-{suffix}" or candidate_name

    @classmethod
    def create_folio(cls, session, user, proposed_name) -> 'Folio':
        folio_id = get_next_folio_id(user)
        folio_name = cls.make_unique(
            session, user.user_id, folio_name_from_filename(proposed_name))
        folio_slug = slugify(folio_name)
        folio = cls(session=session, folio_id=folio_id, name=folio_name,
                    slug=folio_slug, user_id=user.user_id)
        folio.generate_sharing_slug()
        folio.save()
        user.claim_folio(folio)
        folio.load()
        webhook_name = user.username or user.email
        webhook_announce(webhook_name, user.email, "New folio created")
        return folio

    @classmethod
    def create_folio_from_folio(cls, session, existing_folio, user, skip_usage=False):
        new_folio = cls.create_folio(session, user, existing_folio.name)
        for post in existing_folio.posts:
            post_copy = Post.create_post_from_post(session, post, user, skip_usage)
            new_folio.claim_post(post_copy, status=post.status, provenance=PROVENANCE_COPIED)

        comments = Comment.get_all_by_rel(session, AboutEdge, existing_folio)
        orig_user = User.get_by(session, user_id=existing_folio.user_id)
        is_about = AboutEdge(session=session, object=new_folio)
        for comment in comments:
            comment_copy = Comment(session=session, contents=comment.contents)
            comment_copy.is_about = [is_about]
            comment_copy.author = UserEdge(session=session, object=orig_user)
            comment_copy.save()
        return new_folio

    def rename(self, new_name):
        if new_name == self.name:
            pass
        if new_name is None or new_name == "":
            raise NameException("Name cannot be empty")
        if Folio.get_from_name(self._session, new_name, self.user_id, ignore_deleted=True):
            raise NameException("Name must be unique for user")
        folio_with_slug = Folio.get_from_slug(self._session, slugify(new_name), self.user_id, ignore_deleted=True)
        if folio_with_slug and folio_with_slug.folio_id != self.folio_id:
            raise NameException("Slugified name must also be unique")
        self.name = new_name
        self.slug = slugify(new_name)
        self.save()

    @classmethod
    def get_from_slug(cls, session, folio_slug, user_id, ignore_deleted=False) -> 'Folio':
        return cls.get_by(session, owner=user_id, slug=folio_slug, ignore_deleted=ignore_deleted)

    @classmethod
    def get_from_name(cls, session, name, user_id, ignore_deleted=False) -> 'Folio':
        return cls.get_by(session, owner=user_id, name=name, ignore_deleted=ignore_deleted)

    @classmethod
    def get_by_id(cls, session, folio_id) -> 'Folio':
        return cls.get_by(session, folio_id=folio_id)

    @classmethod
    def get_for_current_user(cls, session, current_user: User, shallow=False) -> List['Folio']:
        if not current_user:
            raise Exception("Tried to get folios for current user but current_user is None")

        query_str = "MATCH (p:person { user_id: $current_user_id })-[a:COLLABORATES | OWNS]->(x:folio)-[o:OWNS]->(:post) \
                    WHERE (a.status=$status OR x.owner=$current_user_id) and x.marked_for_deletion is null \
                        WITH x, max(o.date_added) as date_added"
        query_str += cls._build_query_edges()
        # query_str += cls._build_query_order_by()
        query_str += " order by date_added desc"
        records = get_graph_client().query_ro(session, query_str, current_user_id=current_user.user_id, status=COLLABORATOR_STATUS.ACCEPTED.value)
        folios = cls._instances_from_records(session, records, shallow=shallow)  # TODO: change to default True
        return folios

    @classmethod
    def get_for_target_user(
        cls, session, target_user: User,
        current_user: User = None,
        shallow=False
    ) -> List['Folio']:
        if not target_user:
            raise Exception("Tried to get folios for target user but target_user is None")

        if current_user and not isinstance(current_user, User):
            raise ValueError("current_user must be a User object or None")

        public_query_str = "MATCH (x:folio { public: true })<-[:OWNS]-(t:person { user_id: $target_user_id }) \
                           WHERE x.marked_for_deletion is null"

        collab_query_str = "RETURN x UNION  \
                           MATCH (c:person { user_id: $current_user_id })-[:COLLABORATES { status: 'accepted' }] \
                           ->(x:folio)<- \
                           [:OWNS]-(t:person { user_id: $target_user_id }) \
                           WHERE x.marked_for_deletion is null \
                            RETURN x"

        if current_user:
            query_str = "CALL { " + ' '.join([public_query_str, collab_query_str]) + "}"
        else:
            query_str = public_query_str

        query_str += cls._build_query_edges()
        query_str += cls._build_query_order_by()
        records = get_graph_client().query_ro(
            session,
            query_str,
            current_user_id=current_user.user_id if current_user else None,
            target_user_id=target_user.user_id,
            status=COLLABORATOR_STATUS.ACCEPTED.value)
        folios = cls._instances_from_records(session, records, shallow=shallow)
        return folios

    def generate_sharing_slug(self):
        self.sharing_slug = f"{str(uuid.uuid1())}".replace("-", "_")
        return self.sharing_slug

    def claim_post(self, post, status=POST_STATUS_ACCEPTED, provenance=PROVENANCE_UPLOAD):
        posts_rels = self.posts_rels
        pos = None

        if status == POST_STATUS_ACCEPTED:
            pos = len(self.posts) + 1
        post_rel = FolioPostEdge(session=self._session, object=post, provenance=provenance,
                                 date_added=datetime.datetime.now().timestamp(),
                                 status=status,
                                 pos=pos)
        posts_rels.append(post_rel)
        self.posts_rels = posts_rels
        self.save()

    def update_post_status(self, post, status):
        post_edge: FolioPostEdge = next((p for p in self.posts_rels if p.object.post_id == post.post_id), None)
        if post_edge is None:
            raise Exception(f"Tried to update status on a post that is not claimed by this folio (folio_id: '{self.folio_id}'")
        post_edge.status = status
        post_edge.audit_log.append(AuditLogEntry(
            attribute="status",
            value=status,
            timestamp=datetime.datetime.now().timestamp(),
            user_id=self.user_id,
        ))
        if status == POST_STATUS_ACCEPTED:
            positions = [int(p.pos) for p in self.posts_rels if p.pos is not None and p.status != 'archived']
            next_pos = max(positions) + 1 if positions else 1
            post_edge.pos = str(next_pos)
        else:
            post_edge.pos = None
        post_edge.save()

    def remove_post(self, post_id):
        if not any(post.post_id == post_id for post in self.post_objs):
            return False

        is_accepted = any(post_id == p.post_id for p in self.posts)
        if is_accepted and len(self.posts) == 1:
            raise Exception("Cannot remove last post.")

        query_str = "MATCH (:post { post_id: $post_id }) \
            <-[r:OWNS]-(:folio { folio_id: $folio_id }) \
            detach delete r"

        get_graph_client().query(self._session, query_str, post_id=post_id, folio_id=self.folio_id)
        self.load()
        self.move_post(1, 1)  # force renumbering
        return True

    def move_post(self, old_position, new_position):
        if old_position < 1:
            return
        # WIP. Logic of filtering pending posts shouldn't be here.
        # carl thinks we should replace self.post_rels with self.posts or self.accepted_posts. -ccm
        initial_posts = [p for p in self.posts_rels if p.status != POST_STATUS_PENDING]
        initial_posts.sort(key=sort_pos_to_int)
        if new_position > len(initial_posts):
            return
        new_posts = []
        target_post = None
        for index, post in enumerate(initial_posts, 1):
            if index != old_position:
                new_posts.append(post)
            else:
                target_post = post
        new_posts.insert(new_position - 1, target_post)
        for index, post in enumerate(new_posts, 1):
            if "pos" not in post or post.pos != index:
                post.pos = index
                post.save()
        self.load()

    def reorder_posts(self, new_order: List[str]):
        # BRS WIP – may not need this, as it blows up on a reorder after delete
        # if len(new_order) != len(self.posts):
        #     raise Exception("Invalid order")
        for index, post_id in enumerate(new_order):
            for folio_post in self.posts_rels:
                if folio_post.object.post_id == post_id:
                    folio_post.pos = index + 1
                    folio_post.save()
                    break
        self.load()

    def add_message_to_post(self, post: 'Post', message: str):
        from api.models.post import Post
        if not isinstance(post, Post):
            raise ValueError(f"post must be a Post object, got {type(post)}")
        post_edge: FolioPostEdge = next(iter([e for e in self.posts_rels if e.object.post_id == post.post_id]), None)
        if post_edge is None:
            raise Exception(f"Tried to add a message to a post that is not claimed by this folio (folio_id: '{self.folio_id}'")
        post_edge.message = bleach.clean(message, strip=True) if message else None
        post_edge.save()

    def invite_collaborator_by_email(self, invited_user_email: str, role: ROLES):
        if not invited_user_email:
            raise EmailException("Email cannot be empty")
        invited_user = User.get_by_email(self._session, invited_user_email, create_if_missing=True)
        if invited_user.user_id == self.user_id:
            raise Exception("Folio owner cannot be added as collaborator")
        return self.invite_collaborator(invited_user, role)

    def invite_collaborator(self, invited_user: User, role: ROLES):
        if role not in Folio.available_roles():
            raise Exception(f"Role '{role.value}' is not a valid role")
        invited_timestamp = datetime.datetime.now().timestamp()

        query_str = "UNWIND $params as data \
            MATCH (p:person {user_id: $user_id}) \
            MATCH (f:folio {folio_id: $folio_id}) \
            MERGE (p)-[r:COLLABORATES]->(f) \
            ON CREATE SET r = data \
            ON MATCH SET r.is_new = false \
            RETURN r"
        rel_params = {
            'invited_by': self.user_id,
            'role': role.value,
            'status': 'pending',
            'invited_timestamp': invited_timestamp,
            'is_new': True
        }

        results = get_graph_client().query(
            self._session,
            query_str,
            user_id=invited_user.user_id,
            folio_id=self.folio_id,
            params=rel_params)

        if results and results[0]:
            self.load()
            return self.get_collaborator(invited_user)
        else:
            raise Exception(f"Failed to invite collaborator '{invited_user.email}")

    def get_collaborator(self, user: User) -> Collaborator:

        if not user or not isinstance(user, User):
            raise Exception("Tried to get a collaborator that is not a valid User object or None")

        matches = [c for c in self.collaborators if c.user_id == user.user_id]
        if len(matches) > 1:
            raise Exception("User is a collaborator multiple times on this folio, this is a system state that should not occur")

        if len(matches) == 0:
            raise NotFoundException("User is not a collaborator on this folio")

        return matches[0]

    @property
    def collaborators(self) -> List[Collaborator]:
        collabs = []
        if not self.collaborator_rels:
            return collabs
        for rel in self.collaborator_rels:
            collabs.append(Collaborator(session=self._session, **rel.dict(by_alias=True)))
        [(COLLABORATOR_STATUS.map_model_property(c, "status"), ROLES.map_model_property(c, "role"))
            for c in collabs]
        return collabs

    def get_collaborators(self, status: COLLABORATOR_STATUS = None) -> List[Collaborator]:
        if status and status not in COLLABORATOR_STATUS.ALL():
            raise StatusException(f"Status '{str(status)}' is not a valid status")

        return [c for c in self.collaborators if status is None or c.status.value == status.value]

    def update_collaborator_role(
        self,
        user: User,
        role: ROLES = None
    ):

        if not role:
            raise InvalidArgumentException("'role' was None when attempting to update a collaborator")

        if role and role not in Folio.available_roles():
            raise InvalidArgumentException(f"Role '{str(role)}' is not a valid role")

        if not user or not isinstance(user, User):
            raise InvalidArgumentException("Tried to update a collaborator that is not a valid User object or None")

        query = "MATCH (p:person {user_id: $user_id}) -[r:COLLABORATES]->(f:folio {folio_id: $folio_id}) \
                SET r.role = $role \
                RETURN r, p.email, p.user_id"

        results = get_graph_client().query(self._session, query,
                                           user_id=user.user_id,
                                           folio_id=self.folio_id,
                                           now=datetime.datetime.now().timestamp(),
                                           role=role.value if role else None,
                                           )
        if results and results[0]:
            self.load()
            return self.get_collaborator(user)
        raise NotFoundException('Tried to update a collaborator that does not collaborate on this folio')

    def update_collaborator_status(
        self,
        user: User,
        status: COLLABORATOR_STATUS = None
    ):

        if not status:
            raise InvalidArgumentException("'status' was None when attempting to update a collaborator")

        if status and status not in COLLABORATOR_STATUS.ALL():
            raise InvalidArgumentException(f"Status '{str(status)}' is not a valid status")

        if not user or not isinstance(user, User):
            raise InvalidArgumentException("Tried to update a collaborator that is not a valid User object or None")

        query = "MATCH (p:person {user_id: $user_id}) -[r:COLLABORATES]->(f:folio {folio_id: $folio_id}) \
                SET r.status = $status, r.acknowledged_timestamp = $now \
                RETURN r, p.email, p.user_id"

        results = get_graph_client().query(self._session, query,
                                           user_id=user.user_id,
                                           folio_id=self.folio_id,
                                           status=status.value if status else None,
                                           now=datetime.datetime.now().timestamp()
                                           )
        if results and results[0]:
            self.load()
            return self.get_collaborator(user)
        raise NotFoundException('Tried to update a collaborator that does not collaborate on this folio')

    def remove_collaborator(self, user: User):

        if not user or not isinstance(user, User):
            raise InvalidArgumentException("Tried to remove a collaborator that is not a valid User object or None")

        if user.user_id == self.user_id:
            raise InvalidArgumentException("Tried to remove folio owner as collaborator, but folio owner cannot be a collaborator")

        query = " \
                MATCH (p:person {user_id: $user_id}) -[r:COLLABORATES]-> (f:folio {folio_id: $folio_id}) \
                DELETE r \
                RETURN count(r)"
        results = get_graph_client().query(self._session, query, user_id=user.user_id, folio_id=self.folio_id)
        if results and results[0]:
            self.load()
            return
        raise NotFoundException(f"Tried to remove a user {user.email} that does not collaborate on this folio")

    def user_is_collaborator(self, user: User) -> bool:

        if not user or not isinstance(user, User):
            raise InvalidArgumentException("Tried to query a collaborator that is not a valid User object or None")

        return any(c.user_id == user.user_id for c in self.collaborators)

    def permissions_for_user(self, user: User, via_secret_link=False) -> List[PERMISSIONS]:

        default_permissions = [PERMISSIONS.READ] if self.public or via_secret_link else []

        if user is None or user.user_id is None:
            return default_permissions

        if user.user_id == self.user_id:  # fyi using owner not owner_rel
            return PERMISSIONS.ALL()

        for collaborator in self.collaborators:
            if collaborator.user_id == user.user_id:
                return Folio.permissions_for_role(collaborator.role)

        return default_permissions

    def role_for_user(self, user: User) -> ROLES:

        if user and user.user_id == self.user_id:
            return ROLES.OWNER

        if user is None or not self.collaborators:
            return ROLES.NONE

        for c in self.collaborators:
            if user.user_id == c.user_id:
                return c.role

        return ROLES.NONE

    def dict_with_role_and_permissions_for_user(
            self, user: User, by_alias=False, via_secret_link=False, exclude={}) -> 'Folio':

        payload = self.dict(by_alias=by_alias, exclude=exclude)

        if not self.user_has_permission(user, PERMISSIONS.READ_GROUP):
            if "collaborators" in payload:
                del payload["collaborators"]

        if not self.user_has_permission(user, PERMISSIONS.SHARE):
            if "sharing_slug" in payload:
                del payload["sharing_slug"]

        if self.role_for_user(user) == ROLES.NONE:
            if "pending_posts" in payload:
                del payload["pending_posts"]

        latest_post = self.posts_rels and max([p.date_added for p in self.posts_rels]) or 0
        post_count = len(self.posts_rels)

        permissions = self.permissions_for_user(user, via_secret_link)
        role = self.role_for_user(user).value
        return {**payload, "permissions": permissions, "role": role, "latest_post": latest_post, "post_count": post_count}

    @classmethod
    def permissions_for_role(cls, role: ROLES) -> List[PERMISSIONS]:

        if role == ROLES.CONTRIBUTOR:
            return [PERMISSIONS.READ, PERMISSIONS.PROPOSE, PERMISSIONS.DELETE, PERMISSIONS.READ_GROUP, PERMISSIONS.COMMENT]
        elif role == ROLES.REVIEWER:
            return [PERMISSIONS.READ, PERMISSIONS.READ_GROUP, PERMISSIONS.COMMENT]
        elif role == ROLES.EDITOR:
            return [PERMISSIONS.READ, PERMISSIONS.ADD, PERMISSIONS.DELETE, PERMISSIONS.READ_GROUP, PERMISSIONS.COMMENT]
        raise Exception(f"Role '{role.value}' is not a valid role")

    @classmethod
    def available_roles(cls) -> List[ROLES]:
        return [ROLES.REVIEWER, ROLES.CONTRIBUTOR, ROLES.EDITOR]

    def user_has_permission(self, user: User, permission: PERMISSIONS, via_secret_link=False):
        if user and not isinstance(user, User):
            raise InvalidArgumentException("Tried to query permissions for a user that is not a valid User object or None")
        if permission not in PERMISSIONS.ALL():
            raise InvalidArgumentException("Tried to query a permission that is not a valid permission value: " + str(permission))
        return permission in self.permissions_for_user(user, via_secret_link=via_secret_link)
