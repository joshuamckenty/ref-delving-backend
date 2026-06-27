from typing import List, Optional

import pydantic
from pydantic import Field

from api.models import generate_id, utc_now_str
from api.models.base import GraphModel
from api.models.edges import AdminOfEdge, AdminOfInboundEdge, MemberEdge
from api.models.user import User

FREE_ACCOUNT = 'free_account'
INDIVIDUAL_ACCOUNT = 'individual_account'
TEAM_ACCOUNT = 'team_account'
ENTERPRISE_ACCOUNT = 'enterprise_account'

PAID_PLANS = [INDIVIDUAL_ACCOUNT, TEAM_ACCOUNT, ENTERPRISE_ACCOUNT]

STATUS_PAID = "current"
STATUS_OVERDUE = "overdue"
STATUS_TRIAL = 'trial'
STATUS_PENDING_CANCELLATION = 'pending_cancel'
STATUS_CANCELLED = 'cancelled'


class Account(GraphModel):
    __base_label__ = "account"
    __pk_field__ = "account_id"

    account_id: Optional[str] = Field(default_factory=generate_id)
    date_created: Optional[str] = pydantic.Field(default_factory=utc_now_str)
    status: str = STATUS_TRIAL
    plan_type: str = FREE_ACCOUNT
    quantity: int = 1
    stripe_customer_id: Optional[str] = None
    stripe_subscription_id: Optional[str] = None

    members: Optional[List[MemberEdge]] = []
    owner_rel: AdminOfInboundEdge = None

    @property
    def owner(self) -> User:
        return self.owner_rel.subject

    @property
    def is_active(self) -> bool:
        return self.status in [STATUS_OVERDUE, STATUS_PAID, STATUS_TRIAL]

    @classmethod
    def create_account(cls, session, owner_user: User, **kwargs) -> 'Account':
        account = Account(session=session, **kwargs)
        account.claim_user(owner_user)
        ownership = AdminOfEdge(session=session, object=account)
        ownerships = owner_user.ownership_rels or []
        ownerships.append(ownership)
        owner_user.ownership_rels = ownerships
        owner_user.save()
        account.load()
        return account

    def claim_user(self, user):
        membership = self.members or []
        membership.append(MemberEdge(session=self._session, object=user))
        self.members = membership
        self.save()

    def add_member(self, user):
        for member_rel in self.members or []:
            if member_rel.object.user_id == user.user_id:
                return
        self.claim_user(user)

    def remove_member(self, user):
        for member_rel in self.members or []:
            if member_rel.object.user_id == user.user_id:
                member_rel.delete()
