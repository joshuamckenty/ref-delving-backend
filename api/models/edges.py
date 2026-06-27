
from typing import Optional

from api.models.base import GraphEdge, GraphInboundEdge


class AboutEdge(GraphEdge):
    __base_label__ = "ABOUT"


class UserEdge(GraphEdge):
    __base_label__ = "AUTHORED_BY"


class MemberEdge(GraphEdge):
    __base_label__ = "MEMBER_OF"


class MemberInboundEdge(GraphInboundEdge):
    __base_label__ = "MEMBER_OF"


class AdminOfEdge(GraphEdge):
    __base_label__ = "ADMINISTERS"


class AdminOfInboundEdge(GraphInboundEdge):
    __base_label__ = "ADMINISTERS"


class OwnerEdge(GraphEdge):
    __base_label__ = "OWNS"


class OwnerInboundEdge(GraphInboundEdge):
    __base_label__ = "OWNS"


class ClaimedInboundEdge(GraphInboundEdge):
    __base_label__ = "OWNS"
    date_claimed: Optional[str] = None


class LeftEdge(GraphEdge):
    __base_label__ = "LEFT"


class RightEdge(GraphEdge):
    __base_label__ = "RIGHT"


class GeneratedEdge(GraphEdge):
    __base_label__ = "GENERATED"
    date_generated: str


class CompletedInboundEdge(GraphInboundEdge):
    __base_label__ = "COMPLETED"
    date_completed: str
