from typing import List, Optional, Union, ForwardRef

from pydantic import BaseModel, Field, validator
from api.models import generate_id, utc_now_str
from api.models.base import GraphModel
from api.models.edges import AboutEdge, UserEdge
import bleach


class Comment(GraphModel):
    __base_label__ = "comment"
    __pk_field__ = "comment_id"
    __included__ = ["username", "userpicture"]
    comment_id: str = Field(default_factory=generate_id)
    date_added: str = Field(default_factory=utc_now_str)
    contents: str = ""
    is_about: Optional[List[AboutEdge]] = Field(default=[], exclude=True, repr=False, sort_prop='pos')
    author: Optional[UserEdge] = Field(exclude=True, repr=False)
    permissions: List = Field([])

    @validator('contents')
    def bleach_contents(cls, v):  # noqa
        return bleach.clean(v, strip=True)

    @property
    def username(self):
        if not self.author:
            return None
        return self.author.object.username

    @property
    def userpicture(self):
        if not self.author:
            return None
        return self.author.object.picture


class CommentThread(BaseModel):
    delta_id: Optional[str] = None
    folio_id: Optional[str] = None
    comments: List[Comment]
