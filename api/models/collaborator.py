from typing import Optional

from api.models import StringableEnum
from api.models.base import GraphInboundEdge
from api.models.user import ROLES, User


class COLLABORATOR_STATUS(StringableEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"


class CollaboratorInboundEdge(GraphInboundEdge):
    __base_label__ = "COLLABORATES"
    is_new: Optional[bool] = None
    status: COLLABORATOR_STATUS = COLLABORATOR_STATUS.PENDING
    invited_by: Optional[str] = None  # user_id of the user who invited this collaborator
    invited_timestamp: Optional[str] = None
    acknowledged_timestamp: Optional[str] = None
    role: Optional[ROLES] = None


class Collaborator(User, CollaboratorInboundEdge):
    _skip_registry = True

    class Config:
        exclude = {"_session"}  # Collaborators are model objects but cannot hold auth or db connections
        use_enum_values = True
