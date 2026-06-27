from typing import Literal, Optional, Union
from typing_extensions import Self
from pydantic import Field
import pydantic

from api.models import utc_now_str


class AuditLogEntry(pydantic.BaseModel):

    # __fields_set__ = ['attribute', 'value', 'timestamp', 'user_id', 'message']

    attribute: str = Field(..., description="The attribute that was changed")
    value: str = Field(..., description="The new value of the attribute")
    timestamp: Optional[str] = Field(
        None,
        description="The timestamp of the change POSIX timestamp as float",
    )
    user_id: Optional[Union[str, Literal["system"]]] = Field('system', description="The user who made the change, or system"
                                                             )
    message: Optional[str] = Field(None, description="An optional message")

    def __init__(self, **data):
        super().__init__(**data)
        if self.timestamp is None:
            self.timestamp = utc_now_str()
