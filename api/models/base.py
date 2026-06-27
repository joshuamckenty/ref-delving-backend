from __future__ import annotations

import datetime
import inspect
import json
import logging
import re
import traceback
from inspect import isclass
from ipaddress import IPv4Address
from typing import List, Optional, Type, TypeVar

import pydantic
from neo4j import Session

from api.models.audit import AuditLogEntry

_registry = {}

# PRAGMA: If you change this here, you must also change it in docker-compose.yml and in the GCP Cloud Tasks queue config
GCP_DISPATCH_QUEUE_NAME = 'dispatch-queue'
T = TypeVar('T', bound='GraphBase')


def should_exclude(kwargs, prop):
    if 'exclude' not in kwargs:
        return False
    if kwargs['exclude'] is None:
        return False
    if type(kwargs['exclude']) is not dict:
        return False
    if prop not in kwargs['exclude']:
        return False
    return kwargs['exclude'][prop] is True


def deep_json_dumps(value, root=True):
    deep_value = value
    if isinstance(value, list) or isinstance(value, set):
        deep_value = list([deep_json_dumps(x, False) for x in value])
    elif isinstance(value, dict):
        deep_value = {k: deep_json_dumps(v, False) for k, v in value.items()}
    elif isinstance(value, pydantic.BaseModel):
        deep_value = {k: deep_json_dumps(v, False) for k, v in value.dict().items()}
    elif isinstance(value, datetime.datetime):
        deep_value = value.timestamp()
    elif isinstance(value, bytes):
        deep_value = value.decode('utf-8')  # TODO: JMC - Might need utf-16 support here
    elif isinstance(value, IPv4Address):
        deep_value = f"{value}"

    if isinstance(value, (str, int, float, bool, type(None))):
        return value
    try:
        stringified = json.dumps(deep_value)
        return stringified if root else deep_value
    except Exception as e:
        raise e


class GraphBase(pydantic.BaseModel):
    __base_label__: str
    _skip_registry = False
    marked_for_deletion: Optional[str] = None
    _session: Optional[Session] = pydantic.PrivateAttr()

    # PRAGMA - Case insensitive fields are coerced to lowercase when written, and are always
    #          queried using toLower() in Neo4j. Be careful adding key fields here if they
    #          are user-facing - e.g. 'name' would make everyone's display name lowercase.
    __case_insensitive_fields__ = ['email', 'username']

    def __init__(self, *args, **kwargs):
        if 'session' in kwargs:
            self._session = kwargs.pop('session')
        try:
            super().__init__(*args, **kwargs)
        except pydantic.ValidationError as e:
            logging.error(e)
            raise e

    class Config:
        arbitrary_types_allowed = True

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if cls.__name__ not in ['GraphModel', 'GraphEdge', 'GraphInboundEdge'] and cls._skip_registry is False:
            label = cls.__base_label__
            _registry[label] = cls

    @classmethod
    def _class_from_label(cls, label):
        if label not in _registry.keys():
            raise Exception(f'Label {label} does not match a registered Graph Model or Edge')
        return _registry[label]

    @classmethod
    def _props_from_neo4j_node(cls, node):
        props = {}
        for field in node._properties:
            if field not in cls.schema()["properties"]:
                continue
            if cls.schema()["properties"][field].get("type") in ['object', 'array']:
                if node._properties[field] is None:
                    props[field] = None
                elif type(node._properties[field]) is str:
                    props[field] = json.loads(node._properties[field])
                else:
                    props[field] = node._properties[field]
            else:
                props[field] = node._properties[field]
        return props

    def delete(self, timestamp=datetime.datetime.now().isoformat()):
        self.marked_for_deletion = timestamp
        self.save()


class GraphModel(GraphBase):
    """Base class that reads and writes from NEO4J."""
    __base_label__ = "NODE"
    __pk_field__ = "base_id"
    __included__ = []
    __loaded__: bool = pydantic.PrivateAttr(False)

    def field_is_edge(self, field):
        if field not in self.__fields__:
            return False
        field_type = self.__fields__[field].type_
        return isclass(field_type) and issubclass(field_type, GraphEdge) and not issubclass(field_type, GraphInboundEdge)

    def field_is_inbound_edge(self, field):
        if field not in self.__fields__:
            return False
        field_type = self.__fields__[field].type_
        return isclass(field_type) and issubclass(field_type, GraphInboundEdge)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.__fields__:
            if self.field_is_edge(field) and self.__dict__[field]:
                value = self.__dict__[field]
                if isinstance(value, list):
                    for obj in value:
                        obj.subject = self
                else:
                    value.subject = self
            if self.field_is_inbound_edge(field) and self.__dict__[field]:
                value = self.__dict__[field]
                if isinstance(value, list):
                    for obj in value:
                        obj.object = self
                else:
                    value.object = self

    # JMC PRAGMA NOTE! If we set ANY edge on a model, we mark the model LOADED true.
    def __setattr__(self, name, value):
        super().__setattr__(name, value)
        if self.field_is_edge(name):
            if isinstance(value, list):
                for obj in value:
                    obj.subject = self
            elif value:
                value.subject = self
            self.__loaded__ = True
        if self.field_is_inbound_edge(name):
            if isinstance(value, list):
                for obj in value:
                    obj.object = self
            elif value:
                value.object = self
            self.__loaded__ = True

    def __getattribute__(self, field):
        passthru = ['__fields__', '__private_attributes__', 'field_is_edge', 'field_is_inbound_edge', '__loaded__']
        if field not in passthru and (self.field_is_edge(field) or self.field_is_inbound_edge(field)) and not self.__loaded__:
            self.load()
        return super().__getattribute__(field)

    @classmethod
    def _build_query(cls, params):
        query = f"MATCH (x:{cls.__base_label__}) "
        query += cls._build_where_clause({'x': params})
        query += cls._build_query_edges()
        query += cls._build_query_order_by()
        return query

    @classmethod
    def _build_where_clause(cls, target_pairs):
        clauses = []
        for node_alias, params in target_pairs.items():
            for key in params:
                if params[key] is None:
                    clause = f"{node_alias}.{key} is null"
                elif key in cls.__case_insensitive_fields__:
                    clause = f"{node_alias}.{key} = toLower(${node_alias}{key})"
                else:
                    clause = f"{node_alias}.{key} = ${node_alias}{key}"
                clauses.append(clause)
        if clauses:
            return "WHERE " + " and ".join(clauses)

    @classmethod
    def _build_query_edges(cls):
        return """
        CALL {
                    WITH x
                        return null as r, null as y, "self" as dir
                    UNION
                        WITH x
                        OPTIONAL MATCH (x)-[r]->(y)
                        where r.marked_for_deletion is null
                        return r, y, "out" as dir
                    UNION
                        WITH x
                        OPTIONAL MATCH (y)-[r]->(x)
                        where r.marked_for_deletion is null
                        return r, y, "in" as dir
                    }
                RETURN x, r, y, dir
        """

    def is_list_field(self, field):
        return hasattr(self.__fields__[field].outer_type_, '_name') and self.__fields__[field].outer_type_._name == 'List'

    @classmethod
    def _build_query_order_by(cls):
        sorts = []
        for field in cls.__fields__:
            if 'sort_prop' in cls.__fields__[field].field_info.extra:
                sorts.append(F"r.{cls.__fields__[field].field_info.extra['sort_prop']}")
        if not sorts:
            return ""
        return f" order by {', '.join(sorts)}"

    @classmethod
    def _get_all_by(cls, tx, params):
        query = cls._build_query(params)
        full_params = {}
        for key, val in params.items():
            full_params[F"x{key}"] = val
        result = tx.run(query, **full_params)
        objects = []
        for record in result:
            objects.append(record)
        return objects

    @classmethod
    def _get_all_by_rel(cls, tx, label, sub_params, obj_params):
        pred_params = {}
        if sub_params.pop('ignore_deleted', True) is True:
            sub_params['marked_for_deletion'] = None
            pred_params['marked_for_deletion'] = None
        if obj_params.pop('ignore_deleted', True) is True:
            obj_params['marked_for_deletion'] = None
        query = f"MATCH (s)<-[p:{label}]-(x:{cls.__base_label__}) "
        query += cls._build_where_clause({'s': sub_params, 'x': obj_params, 'p': pred_params})
        query += cls._build_query_edges()
        query += cls._build_query_order_by()
        full_params = {}  # {'slabel': label}
        for key, val in sub_params.items():
            full_params[f's{key}'] = val
        for key, val in obj_params.items():
            full_params[f'x{key}'] = val
        result = tx.run(query, **full_params)
        objects = []
        for record in result:
            objects.append(record)
        return objects

    @classmethod
    def _validate_params(cls, params):
        if params.pop('ignore_deleted', True) is True:
            params['marked_for_deletion'] = None
        for key in params.keys():
            if key not in cls.__fields__.keys() and key not in cls.schema()['properties'].keys():
                raise KeyError(f"'{key}' is not a valid field for '{cls.__name__}'.")
        return params

    def _is_target_edge(self, inbound, field):
        if inbound and self.field_is_inbound_edge(field):
            return True
        if not inbound and self.field_is_edge(field):
            return True
        return False

    def _target_fields(self, rel_type, inbound):
        if not rel_type:
            return
        for field in self.__fields__:
            field_type = self.__fields__[field].type_
            if not self._is_target_edge(inbound, field) or rel_type != field_type.__base_label__:
                continue
            yield field

    def _hydrate_edge(self, rel_type, rel_node, object_types, object_node, inbound=False):
        fields = self._target_fields(rel_type, inbound)
        for field in fields:
            is_list = self.is_list_field(field)
            if is_list and self.__dict__[field] is None:
                self.__dict__[field] = []
            field_type = self.__fields__[field].type_

            object_type = list(object_types)[0]
            object_cls = self._class_from_label(object_type)
            object_inst = object_cls(session=self._session, **object_cls._props_from_neo4j_node(object_node))
            params = {}
            if inbound:
                params = {'object': self, 'subject': object_inst}
            else:
                params = {'object': object_inst, 'subject': self}
            params.update(field_type._props_from_neo4j_node(rel_node))
            if is_list:
                self.__dict__[field].append(field_type(session=self._session, **params))
            else:
                self.__dict__[field] = field_type(session=self._session, **params)

    @classmethod
    def get_by(cls: Type[T], session, **kwargs) -> T:
        instances = cls.get_all_by(session, **kwargs)
        if len(instances) < 1:
            return None
        if len(instances) > 1:
            raise Exception('Multiple results returned by get_by')
        return instances[0]

    @classmethod
    def get_all_by(cls, session, **kwargs):
        shallow = kwargs.pop('shallow', False)
        params = cls._validate_params(kwargs)
        records = session.execute_read(cls._get_all_by, params)
        return cls._instances_from_records(session, records, shallow)

    @classmethod
    def get_all_by_rel(cls, session, rel_cls, target_node, sub_params=None, obj_params=None):
        if not sub_params:
            sub_params = {}
        if not obj_params:
            obj_params = {}
        pk = target_node.__dict__[target_node.__pk_field__]
        label = rel_cls.__base_label__
        sub_params[target_node.__pk_field__] = pk
        records = session.execute_read(cls._get_all_by_rel, label, sub_params, obj_params)
        return cls._instances_from_records(session, records)

    @classmethod
    def _instances_from_records(cls, session, records, shallow=False):
        instances = {}
        for [record_node, rel_node, target_node, direction] in records:
            if record_node and not record_node[cls.__pk_field__] in instances:
                instances[record_node[cls.__pk_field__]] = cls(session=session, **cls._props_from_neo4j_node(record_node))
            if not shallow and direction != "self" and rel_node is not None and target_node is not None:
                inbound = (direction == "in")
                instances[record_node[cls.__pk_field__]]._hydrate_edge(
                    rel_node.type, rel_node, target_node.labels, target_node, inbound=inbound)
        instances_list = list(instances.values())
        for i in instances_list:
            i.__loaded__ = True
        return instances_list

    def dict(self, *args, **kwargs):

        # support for exclude as a list of properties
        if 'exclude' in kwargs and isinstance(kwargs['exclude'], list):
            kwargs['exclude'] = {x: None for x in kwargs['exclude']}

        # support for single prop exclude
        if 'exclude' in kwargs and isinstance(kwargs['exclude'], str):
            kwargs['exclude'] = {kwargs['exclude']: None}

        result = dict(super().dict(*args, **kwargs))
        for prop in self.__included__:
            if should_exclude(kwargs, prop):
                continue
            val = self.__getattribute__(prop)
            if isinstance(val, list):
                result.update({prop: [hasattr(x, 'dict') and x.dict(*args, **kwargs) or x for x in val]})
            elif hasattr(val, "dict"):
                localargs = {**kwargs}
                if 'exclude' in kwargs and kwargs['exclude'] is not None and prop in kwargs['exclude']:
                    localargs['exclude'] = kwargs['exclude'][prop]
                result.update({prop: val.dict(*args, **localargs)})
            else:
                result.update({prop: val})

        # if the property in 'exclude' is a list, pydantic refuses to exclude it
        if 'exclude' in kwargs and kwargs['exclude'] is not None:
            for key in kwargs['exclude'].keys():
                if key in self.__fields__ and self.is_list_field(key):
                    result.pop(key, None)

        return result

    def json(self, *args, **kwargs):
        result = self.dict(*args, **kwargs)
        return json.dumps(result)

    @classmethod
    def _write_record(cls, tx, **kwargs):
        try:

            for key in kwargs.keys():
                if key not in cls.__fields__.keys() and key not in cls.schema()['properties'].keys():
                    raise KeyError(f"'{key}' is not a valid field for '{cls.__name__}'.")

                if key in cls.__case_insensitive_fields__:
                    kwargs[key] = kwargs[key].lower()

            result = tx.run(
                f"""UNWIND $params as data
                    MERGE (x:{cls.__base_label__} {{ {cls.__pk_field__}: '{kwargs[cls.__pk_field__]}' }})
                    SET x = data RETURN x""",
                params=kwargs,
            )
            record = result.single()
            if record is None:
                return None
            return record[0]
        except Exception as e:
            logging.error(f"Error writing record: {e}, kwargs: {kwargs}")
            raise e

    def save(self):
        params = {}
        edges: List[GraphEdge] = []
        fieldname = None
        for field, value in self:
            # PRAGMA - permissions should never be stored with any data in neo4j
            if field == 'permissions':
                continue
            if field not in self.__fields__:
                continue
            fieldname = self.__fields__[field].alias and self.__fields__[field].alias or field
            if self.field_is_edge(fieldname) and self.__dict__[fieldname]:
                edges.append(value)
                continue
            if self.field_is_inbound_edge(fieldname):
                continue
            if value is not None and field not in self.__included__ and field[:1] != "_":
                if isinstance(value, dict) or isinstance(value, list):
                    params[fieldname] = deep_json_dumps(value)
                else:
                    params[fieldname] = value
        result = self._session.execute_write(self._write_record, **params)
        for edge in edges:
            if isinstance(edge, list):
                for obj in edge:
                    obj: GraphEdge = obj
                    obj.save()
            else:
                edge.save()
        return result

    def load(self):
        for field in self.__fields__:
            if self.field_is_edge(field) or self.field_is_inbound_edge(field):
                self.__dict__[field] = None
        params = {self.__pk_field__: self.__getattribute__(self.__pk_field__)}
        records = self._session.execute_read(self._get_all_by, params)
        for [record_node, rel_node, target_node, direction] in records:
            if not record_node:
                return

            props = self._props_from_neo4j_node(record_node)
            for key, val in props.items():
                try:
                    self.__setattr__(key, val)
                except Exception as e:
                    for name, field in self.__fields__.items():
                        if key == field.alias:
                            self.__setattr__(name, val)
            if direction != "self" and rel_node is not None and target_node is not None:
                inbound = (direction == "in")
                self._hydrate_edge(rel_node.type, rel_node, target_node.labels, target_node, inbound=inbound)
        self.__loaded__ = True

    def ensure_loaded(self):
        if not self.__loaded__:
            self.load()
        return True


class GraphEdge(GraphBase):
    __base_label__ = "EDGE"
    object: Optional['GraphModel'] = pydantic.Field(exclude=True, repr=False, default=None)
    subject: Optional['GraphModel'] = pydantic.Field(exclude=True, repr=False, default=None)

    @classmethod
    def __direction__(cls):
        return f"MERGE (a)-[r:{cls.__base_label__}]->(b)"

    class Config:
        arbitrary_types_allowed = True

    def save(self):
        params = {'object': self.object, 'subject': self.subject}
        for field, value in self.__dict__.items():
            if value is not None and field[:1] != "_":
                if isinstance(value, list) or isinstance(value, dict):
                    params[field] = deep_json_dumps(value)
                else:
                    params[field] = value
        return self._session.execute_write(self._write_edge_record, **params)

    @classmethod
    def _write_edge_record(cls, tx, object, subject, **kwargs):
        object_pk = object.__dict__[object.__pk_field__]
        subject_pk = subject.__dict__[subject.__pk_field__]
        try:
            query = f"""UNWIND $params as data
                    MATCH (a:{subject.__base_label__} {{ {subject.__pk_field__}: $subject_pk }})
                    MATCH (b:{object.__base_label__} {{ {object.__pk_field__}: $object_pk }})
                    {cls.__direction__()}
                    SET r = data RETURN r"""
            result = tx.run(query, params=kwargs, subject_pk=subject_pk, object_pk=object_pk)
            record = result.single()
            if record is None:
                return None
            return record[0]
        except Exception as e:
            logging.error(f"Error writing record: {e}, kwargs: {kwargs}")
            raise e

    def dict(self, *args, **kwargs):
        return non_recursing_edge_dict(self, *args, **kwargs)

    def delete(self, timestamp=datetime.datetime.now().isoformat()):
        super().delete(timestamp=timestamp)
        if self.object:
            self.object.load()
        if self.subject:
            self.subject.load()


class GraphInboundEdge(GraphEdge):
    __base_label__ = "INBOUNDEDGE"

    @classmethod
    def __direction__(cls):
        return f"MERGE (a)<-[r:{cls.__base_label__}]-(b)"

    def dict(self, *args, **kwargs):
        return non_recursing_edge_dict(self, *args, **kwargs)


def non_recursing_edge_dict(edge, *args, **kwargs):
    edge_dict = GraphBase.dict(edge, *args, **kwargs)
    frames = traceback.extract_stack()
    if len([True for frame in frames if frame.filename == frames[-1].filename and frame.lineno == frames[-1].lineno]) > 1:
        return edge_dict
    if issubclass(edge.__class__, GraphInboundEdge):
        subject = edge.subject and edge.subject.dict(*args, **kwargs) or {}
        subject.update(edge_dict)
        return subject
    else:
        object = edge.object and edge.object.dict(*args, **kwargs) or {}
        object.update(edge_dict)
        return object
