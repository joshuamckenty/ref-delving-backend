import hashlib
import logging
import sys
from datetime import datetime, timezone
from enum import Enum
from os import environ
from typing import Type, TypeVar, Union

import pydantic
import shortuuid
from google.cloud import storage
from neo4j import GraphDatabase
from slugify import slugify

T = TypeVar('T')

# handler = logging.StreamHandler(sys.stdout)
# handler.setLevel(logging.DEBUG)
# logging.getLogger("neo4j").addHandler(handler)
# logging.getLogger("neo4j").setLevel(logging.DEBUG)

DELTA_PROCESSING_TIMEOUT_SECONDS = 60 * 2  # 2 minutes
SCAN_PROCESSING_TIMEOUT_SECONDS = 30  # 30 seconds


class StringableEnum(Enum):
    @classmethod
    def from_str(cls: Type[T], value: str = None) -> Union[T, None]:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError(f"{type(cls).__name__}.from_str() expects a string")
        for r in cls:
            if value.lower() == r.value:
                return r

    @classmethod
    def ALL(cls, str=False):  # noqa
        return [r.value if str else r for r in cls]

    @classmethod
    def map_model_property(cls, model: pydantic.BaseModel, property: str):

        if not isinstance(model, pydantic.BaseModel):
            raise ValueError("map_model_property: expects model to be a pydantic BaseModel")
        if not isinstance(property, str):
            raise ValueError("map_model_property: expects property to be a string")
        if property not in model.__dict__:
            raise ValueError(f"map_model_property: expects '{property}' to be a property of '{type(model).__name__}' model")
        if not model.__dict__[property]:
            return
        for r in cls:
            if isinstance(model.__dict__[property], cls):
                return
            if model.__dict__[property].lower() == r.value.lower():
                model.__dict__[property] = r
                return
        raise ValueError("map_model_property: value not found in enum")


class PERMISSIONS(StringableEnum):
    READ = "read"               # can I read the folio
    DELETE = "delete"           # can I delete the folio
    REORDER = "reorder"         # can I reorder items in the folio
    ADD = "add"                 # can I add version to the folio directly
    APPROVE = "approve"         # can I review and approve other people's draft versions.
    PROPOSE = "propose"         # can I upload a file as a proposed version
    SHARE = "share"             # can I change the sharing permissions of the folio
    RENAME = "rename"           # can I rename the folio
    COMMENT = "comment"         # can I add comments to a folio or post?
    EDIT = "edit"               # can I edit a comment.
    READ_GROUP = "read_group"   # can I see the other collaborators?


def storage_client_factory():
    return storage.Client()


environ["GRAPH_NAME"] = "neo4j"


class Graph:

    def __init__(self, uri, user, password):
        self.driver = GraphDatabase.driver(uri, auth=(user, password), max_connection_lifetime=115)
        self.strong_ref = logging.getLogger("neo4j")
        # self.driver.verify_connectivity()
        self.graph_bookmarks = []

    def close(self):
        self.driver.close()

    def __del__(self):
        self.close()
        del self.driver
        self.strong_ref = None

    def query_ro(self, session, querystring, **kwargs):
        result = session.execute_read(
            self._simple_read_query, querystring, **kwargs)
        self.graph_bookmarks.append(session.last_bookmark())
        return result

    def query(self, session, querystring, **kwargs):
        result = session.execute_write(
            self._simple_read_query, querystring, **kwargs)
        self.graph_bookmarks.append(session.last_bookmark())
        return result

    @staticmethod
    def _simple_read_query(tx, querystring, **kwargs):
        result = tx.run(querystring, **kwargs)
        values = []
        for record in result:
            values.append(record.values())
        return values


graph_instance = None


def get_graph_client() -> Graph:
    global graph_instance
    if not graph_instance:
        graph_instance = Graph(environ["NEO_URI"], environ["NEO_USER"], environ["NEO_PW"])
    return graph_instance


def slug4graph(text):
    replacements = [['-', '_'], ['.', '_'], ['@', '_']]
    return slugify(text, separator="_", replacements=replacements)


def generate_id():
    return shortuuid.uuid()


def utc_now_str():
    return datetime.now(timezone.utc).isoformat()


def utc_now():
    return datetime.now(timezone.utc)


def gravatar_url(email):
    clean_email = email.lower().encode("utf-8")
    return "https://www.gravatar.com/avatar/" + hashlib.md5(clean_email).hexdigest() + "?d=retro"


__all__ = [storage_client_factory, generate_id, utc_now_str, gravatar_url, PERMISSIONS]
