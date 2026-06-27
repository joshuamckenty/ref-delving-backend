import datetime
import re
import uuid
from os import environ
from typing import List, Optional, Tuple

from better_profanity import profanity
from google import auth
from google.auth import compute_engine
from google.auth.transport import requests
from google.cloud import storage
from pydantic import Field
from slugify import slugify

from api.auth import DelvingAuth0User
from api.comms import send_welcome_email
from api.google import queue_google_task
from api.models import (StringableEnum, generate_id, get_graph_client,
                        gravatar_url)
from api.models.base import GCP_DISPATCH_QUEUE_NAME, GraphModel
from api.models.edges import AdminOfEdge, MemberInboundEdge
from api.models.post import MIME_TYPE_XLSX, bucket_name_for_user, get_bucket
from api.stripe import create_usage_record
from engine.utils import guess_mime_type_from_filename

profanity.add_censor_words(
    [
        "delving",
        "excel",
        "microsoft",
        "office",
        "spreadsheet",
        "xlsx",
        "xls",
        "about",
        "careers",
        "faq",
        "privacy",
        "terms",
        "legal",
        "pilot",
        "beta",
    ]
)


def get_next_user_id():
    return f"user{str(uuid.uuid1())}".replace("-", "_")


class ROLES(StringableEnum):
    OWNER = "owner"
    CONTRIBUTOR = "contributor"
    REVIEWER = "reviewer"
    EDITOR = "editor"
    NONE = "none"


class User(GraphModel):
    __base_label__ = "person"
    __pk_field__ = "user_id"

    user_id: str = Field(default_factory=generate_id)
    auth0id: Optional[str] = None
    username: Optional[str] = None
    name: Optional[str] = None
    email: Optional[str] = None
    picture: Optional[str] = None
    waitlist_signup_timestamp: Optional[str] = None
    invited_timestamp: Optional[str] = None
    ownership_rels: Optional[List[AdminOfEdge]] = Field(default=[], exclude=True, repr=False)
    membership_rels: Optional[List[MemberInboundEdge]] = Field(default=[], exclude=True, repr=False)

    def __init__(self, **data):
        super().__init__(**data)
        if 'username' in data:
            self.username = data['username'].lower()
        if 'email' in data:
            self.email = data['email'].lower()

    @property
    def plans(self):
        if not self.membership_rels:
            self.membership_rels = []
        return [m.subject.ensure_loaded() and m.subject for m in self.membership_rels]

    @property
    def plan_types(self):
        return [a.plan_type for a in self.plans]

    @property
    def active_plans(self):
        return [a for a in self.plans if a.is_active]

    def get_accounts(self):
        return self.plans
        # accounts = []
        # if not self.ownership_rels:
        #     return accounts
        # for ownership in self.ownership_rels:
        #     if not ownership.object.__loaded__:  # JMC - SLOW! Fix by doing a bulk load of inbound graph objects...
        #         ownership.object.load()
        #     accounts.append(ownership.object)
        # return accounts

    def free_account(self):
        from api.models.account import FREE_ACCOUNT
        if not self.ownership_rels:
            return None
        for ownership in self.ownership_rels:
            # ownership.object.load()
            if ownership.object.plan_type == FREE_ACCOUNT:
                return ownership.object
        return None

    @classmethod
    def create_user(cls, session, **data):
        from api.models.folio import Folio

        user = User(session=session, **data)
        user.save()
        return user

    @property
    def auth0ids(self):
        return [self.auth0id]

    def generate_upload_policy(self, filename: str = None):
        mime_type = filename and guess_mime_type_from_filename(
            filename) or MIME_TYPE_XLSX
        auth_request = requests.Request()
        signing_credentials = None
        try:
            signing_credentials = compute_engine.IDTokenCredentials(auth_request, "")
        except auth.exceptions.TransportError as e:
            (signing_credentials, project_id) = auth.default()
        client = storage.Client(credentials=signing_credentials)
        bucket = get_bucket(bucket_name_for_user(self.user_id))
        # Have to have a policy statement for every field in the form
        conditions = [
            ["starts-with", "$key", ""],
            [
                "starts-with",
                "$content-type",
                ""  # mime_type,
            ],
            ["starts-with", "$content-disposition", "attachment"],
        ]
        return bucket.generate_upload_policy(conditions, client=client)

    def public_folios(self):
        from api.models.folio import Folio

        folios = Folio.get_for_target_user(self._session, target_user=self, current_user=None)
        return folios

    def queue_sample_folio_creation(self):
        formatted_user_id = self.user_id.replace('|', '')
        task_name = f"{formatted_user_id}-add-users-sample-folio"
        process_path = f"/task/user/add-sample-folios/{self.user_id}"
        queue_name = GCP_DISPATCH_QUEUE_NAME
        print(f"Queueing sample folio creation for {self.user_id}")
        queue_google_task(task_name, process_path, queue_name)

    def folios(self):
        from api.models.folio import Folio

        folios = Folio.get_for_current_user(self._session, self)

        if len(folios) == 0:
            if all([environ.get("NEW_USER_COPY_FOLIOS_FROM_USER_WITH_EMAIL", "") != "",
                    environ.get("QUEUES_AVAILABLE", "False") == "True",
                    self.email[:5] != "anon+"
                    ]):
                self.queue_sample_folio_creation()
            else:
                print(f"No queues or no sample user (user.folios for {self.user_id}).")
        return folios

    def folios_visible_to_user(self, current_user: 'User'):
        from api.models.folio import Folio
        folios = Folio.get_for_target_user(self._session, target_user=self, current_user=current_user)
        return folios

    def pending_folio_invites(self):
        from api.models.collaborator import COLLABORATOR_STATUS
        from api.models.folio import Folio
        query = "MATCH (ip:person {user_id: $user_id}) -[ir:COLLABORATES { status: $status }]->(x:folio) "
        query += "WHERE x.marked_for_deletion is null"
        query += Folio._build_query_edges()
        query += Folio._build_query_order_by()
        records = get_graph_client().query_ro(self._session, query, user_id=self.user_id, status=COLLABORATOR_STATUS.PENDING.value)
        return Folio._instances_from_records(self._session, records)

    @classmethod
    def get_waitlisted_users(cls, session):
        query_str = "MATCH (x:person) \
                     WHERE x.waitlist_signup_timestamp IS NOT NULL \
                       AND x.invited_timestamp IS NULL"
        query_str += cls._build_query_edges()
        query_str += cls._build_query_order_by()
        records = get_graph_client().query_ro(session, query_str)
        return cls._instances_from_records(session, records)

    @classmethod
    def get_or_create_from_auth0_user(cls, session, auth0_user: DelvingAuth0User):
        from api.models.account import (  # PRAGMA JMC: Avoid circular import
            FREE_ACCOUNT, Account)
        user = cls.get_by(session, auth0id=auth0_user.id)
        if not user:
            name = auth0_user.retrieve_name()

            email_lower = auth0_user.email.lower()

            user = cls.get_by(session, email=email_lower)
            if user:
                user.auth0id = auth0_user.id
                user.name = name
                if user.email != email_lower:
                    user.email = email_lower
                user.save()
            else:
                username = cls.generate_username_from_string(session, name)
                user = cls.create_user(session=session,
                                       username=username,
                                       user_id=auth0_user.id,
                                       email=auth0_user.email,
                                       auth0id=auth0_user.id,
                                       name=name)
            send_welcome_email(user)
        if not user.picture:
            user.picture = gravatar_url(auth0_user.email)
            user.save()
        if not user.free_account():
            Account.create_account(
                session=session,
                owner_user=user,
                plan_type=FREE_ACCOUNT)
            user.load()
        return user

    @classmethod
    def generate_username_from_string(cls, session, seed):
        candidate_username = slugify(seed.split("@")[0])
        # if profanity.contains_profanity(candidate_username):
        #     raise Exception("Username contains profanity.")
        return cls.suggest_available_username(session, candidate_username)

    @classmethod
    def suggest_available_username(cls, session, candidate_username):
        suffix = 0
        name_is_unique = False
        while not name_is_unique:
            existing_user = cls.get_by_username(session,
                                                suffix > 0 and f"{candidate_username}-{suffix}" or candidate_username
                                                )
            if not existing_user:
                name_is_unique = True
            else:
                suffix += 1
        return suffix > 0 and f"{candidate_username}-{suffix}" or candidate_username

    @classmethod
    def candidate_username_is_valid(cls, session, candidate_username) -> Tuple[bool, str]:
        if profanity.contains_profanity(candidate_username):
            return (False, "Username is not available.")
        elif len(candidate_username) < 3:
            return (False, "Username must be at least 3 characters.")
        elif len(candidate_username) > 32:
            return (False, "Username cannot be more than 32 characters.")
        elif not re.match(r"^(?:[a-zA-Z0-9]+(?:[-._]*?[a-zA-Z0-9]+)+)$", candidate_username):
            return (
                False,
                """Username can only contain alphanumeric characters and one hyphen, \
            underscore, or period. It must start and end with an alphanumeric character.""",
            )
        elif (cls.get_by_username(session, candidate_username)):
            return (False, "Username is not available.")
        else:
            return (True, "")

    @classmethod
    def get_by_username(cls, session, username) -> 'User':
        return cls.get_by(session, username=username)

    @classmethod
    def get_by_auth0id(cls, session, auth0id) -> 'User':
        return cls.get_by(session, auth0id=auth0id)

    @classmethod
    def get_by_email(cls, session, email, create_if_missing=False) -> 'User':
        email = email.lower()
        user = cls.get_by(session, email=email)
        if not user and create_if_missing:
            user = cls.create_user(session=session,
                                   name=None,
                                   auth0id=None,
                                   username=cls.generate_username_from_string(session, email),
                                   email=email)
        return user

    def claim_folio(self, folio):
        query_str = f"MATCH (p:person {{ user_id: '{self.user_id}' }}) \
                      MATCH (f:folio {{ folio_id: '{folio.folio_id}' }}) \
                       MERGE (p)-[r:OWNS {{ provenance: 'upload', \
                            date_claimed: '{datetime.datetime.now().timestamp()}' }}]\
                        ->(f)"
        get_graph_client().query(self._session, query_str)

    def claim_post(self, post, skip_usage=False):
        get_graph_client().query(self._session,
                                 f"MATCH (p:person {{ user_id: '{self.user_id}' }}) \
                MATCH (x:post {{ post_id: '{post.post_id}' }}) \
                MERGE (p)-[r:OWNS {{ provenance: 'upload', \
                    date_claimed: '{datetime.datetime.now().timestamp()}' }}]->(x)"
                                 )
        if skip_usage:
            return
        # Get subscription ID for current sub
        # IF it's a metered account, create usage record
        # TODO: Meter it against the account that contains this post
        from api.models.account import INDIVIDUAL_ACCOUNT
        if self.membership_rels and self.membership_rels[0].subject.plan_type == INDIVIDUAL_ACCOUNT:
            create_usage_record(self.membership_rels[0].subject.stripe_subscription_id, 1)

    def complete_review(self, review):
        get_graph_client().query(self._session,
                                 f"MATCH (p:person {{ user_id: '{self.user_id}' }}) \
                MATCH (x:review {{ review_id: '{review.review_id}' }}) \
                MERGE (p)-[r:COMPLETED {{ date_completed: '{datetime.datetime.now().timestamp()}' }}]->(x)"
                                 )
