from datetime import datetime
from enum import Enum
from typing import List, Optional, Set

from pydantic import Field
from api.models.base import GraphEdge, GraphModel, deep_json_dumps
from api.models import StringableEnum
import pytest


class ExampleModel(GraphModel):
    __base_label__ = "test"
    __pk_field__ = "biz"
    __included__ = ["foo"]
    biz: str = ""
    biff: Optional[str] = None

    @property
    def foo(self):
        return "bar"


class ExampleModel2(GraphModel):
    __base_label__ = "test2"
    __pk_field__ = "baz"
    __included__ = ["fod"]
    baz: str = ""
    baff: Optional[str] = None

    @property
    def fod(self):
        return "barn"


class TestBaseModel:
    def test_get_all_by_throws_a_missing_property_exception(self, session):
        with pytest.raises(Exception):
            ExampleModel.get_all_by(session, missing_param="missing")

    def test_get_by_throws_a_missing_property_exception(self, session):
        with pytest.raises(Exception):
            ExampleModel.get_by(session, missing_param="missing")

    def test_included_properties_are_in_the_dict(self, session):
        test = ExampleModel(session=session)
        assert "foo" in test.dict()
        assert test.foo == "bar"
        assert test.dict()["foo"] == test.foo

    def test_saved_properties_can_be_reloaded(self, session):
        test_string = "Save this \\ InSANE valu@$%"
        model1 = ExampleModel(session=session, biz="some_biz")
        model1.biff = test_string
        model1.save()

        model2 = ExampleModel.get_by(session, biz="some_biz")
        assert model2.biz == model1.biz
        assert model2.biff == model1.biff == test_string

        second_test_string = "New value"
        model2.biff = second_test_string
        model2.save()
        model1.load()

        assert model1.biff == model2.biff == second_test_string

        model3 = ExampleModel.get_by(session, biz="some_biz", biff=second_test_string)
        assert model3 == model2

    def test_get_all_by_only_returns_records_with_matching_base_label(self, session):
        test_string = "Save this \\ InSANE valu@$%"
        test = ExampleModel(session=session, biz="some_biz")
        test.biff = test_string
        test.save()

        model_one_records = ExampleModel.get_all_by(session)
        assert len(model_one_records) == 1

        model_two_records = ExampleModel2.get_all_by(session)
        assert len(model_two_records) == 0

    def test_get_all_by_returns_all_records(self, session):
        # This test must run last because
        # it adds two records to the database
        # PRAGMA: leave this comment -B
        test_string = "Save this \\ InSANE valu@$%"
        first_model = ExampleModel(session=session, biz="some_biz")
        first_model.biff = test_string
        first_model.save()

        second_model = ExampleModel(session=session, biz="some_biz2")
        second_model.biff = test_string
        second_model.save()

        all_models = ExampleModel.get_all_by(session)
        assert len(all_models) == 2
        assert first_model in all_models
        assert second_model in all_models

    def test_deep_json_dumps(self, session):
        assert deep_json_dumps("foo") == "foo"
        assert deep_json_dumps(1) == 1
        assert deep_json_dumps(1.0) == 1.0
        assert deep_json_dumps(True) == True
        assert deep_json_dumps(None) == None
        assert deep_json_dumps([1, 2, 3]) == "[1, 2, 3]"
        assert deep_json_dumps({"foo": "bar"}) == '{"foo": "bar"}'
        assert (
            deep_json_dumps(ExampleModel(session=session))
            == '{"marked_for_deletion": null, "biz": "", "biff": null, "foo": "bar"}'
        )
        assert (
            deep_json_dumps([ExampleModel(session=session)])
            == '[{"marked_for_deletion": null, "biz": "", "biff": null, "foo": "bar"}]'
        )
        assert (
            deep_json_dumps({"foo": ExampleModel(session=session)})
            == '{"foo": {"marked_for_deletion": null, "biz": "", "biff": null, "foo": "bar"}}'
        )
        d = datetime.now()
        assert (
            deep_json_dumps([ExampleUnserializable(
                session=session,
                bad_date=d,
                bad_set=set([1, 2, 3])
            )]) == '[{"marked_for_deletion": null, "id": "", "bad_date": ' + str(d.timestamp()) + ', "bad_set": [1, 2, 3]}]'
        )

    @pytest.mark.skip(reason="Not implemented in this branch")
    def test_get_all_by_with_bad_kwarg_fails(self, session):
        with pytest.raises(KeyError):
            ExampleModel.get_all_by(session, bax="le-nonexistent-key")


class ExampleModelWithTypes(GraphModel):
    __base_label__ = "test"
    __pk_field__ = "id"
    id: str = ""
    dict_field: Optional[dict] = None
    list_field: Optional[list] = None


class ExampleUnserializable(GraphModel):
    __base_label__ = "test"
    __pk_field__ = "id"
    id: str = ""
    bad_date: Optional[datetime] = None
    bad_set: Optional[Set] = None


class TestBaseModelDataTypes:
    def test_dict_data_types(self, session):
        sample_dict = {"Foo": 1, "Bar": 2}
        test_model = ExampleModelWithTypes(session=session, id="a model", dict_field=sample_dict)
        test_model.save()

        fresh_model = ExampleModelWithTypes.get_by(session, id="a model")
        assert fresh_model.dict_field == sample_dict

    def test_list_data_types(self, session):
        sample_list = ["Foo", "bar", "BAZ"]
        test_model = ExampleModelWithTypes(
            session=session, id="another model", list_field=sample_list
        )
        test_model.save()

        fresh_model = ExampleModelWithTypes.get_by(session, id="another model")
        assert fresh_model.list_field == sample_list

    def test_stringable_enum(self, session):
        class _TestEnum(StringableEnum):
            FOO = "foo"
            BAR = "bar"

        assert _TestEnum.from_str("foo") == _TestEnum.FOO
        assert _TestEnum.from_str("bing") is None
        assert _TestEnum.from_str(None) is None

        test_model_valid = ExampleModel(session=session, biz="foo")

        test_model_invalid = ExampleModel(session=session, biz="baz")

        test_model_valid.save()
        test_model_invalid.save()

        valid_model = ExampleModel.get_by(session, biz="foo")
        invalid_model = ExampleModel.get_by(session, biz="baz")

        _TestEnum.map_model_property(valid_model, "biz")
        assert isinstance(valid_model.biz, _TestEnum)
        assert valid_model.biz == _TestEnum.FOO

        with pytest.raises(ValueError):
            _TestEnum.map_model_property(invalid_model, "biz")
        assert invalid_model.biz == "baz"


class AboutEdge(GraphEdge):
    __base_label__ = "about"
    date_added: Optional[str] = None


class SortedEdge(GraphEdge):
    __base_label__ = "sorted_edge"
    pos: str = None
    __sorted_by__ = "pos"
    __sorted_dir__ = "ASC"


class ExampleModelWithEdge(GraphModel):
    __base_label__ = "test"
    __pk_field__ = "example_id"
    example_id: str = ""
    is_about: Optional[AboutEdge]


class ExampleModelWithListOfEdges(GraphModel):
    __base_label__ = "test_plurality"
    __pk_field__ = "example_id"
    example_id: str = ""
    is_about: Optional[List[AboutEdge]]


class ExampleModelWithListOfSortedEdges(GraphModel):
    __base_label__ = "test_plurality"
    __pk_field__ = "example_id"
    example_id: str = ""
    is_about: Optional[List[SortedEdge]] = Field(sort_prop="pos")


class TestEdgeModel:
    def test_model_can_load_and_save_edge(self, session):
        creation_time = datetime.now().isoformat()
        model1 = ExampleModelWithEdge(session=session, example_id="model1")
        model2 = ExampleModelWithEdge(session=session, example_id="model2")
        model2.save()
        is_about = AboutEdge(session=session, object=model2, date_added=creation_time)
        model1.is_about = is_about
        model1.save()

        assert isinstance(model1.is_about, GraphEdge)
        assert model1.is_about.object == model2
        assert model1.is_about.date_added == creation_time

        fresh_model1 = ExampleModelWithEdge.get_by(session=session, example_id="model1")
        fresh_model2 = ExampleModelWithEdge.get_by(session=session, example_id="model2")
        assert fresh_model1.is_about.object == fresh_model2
        assert fresh_model1.is_about.date_added == creation_time

    def test_model_can_have_list_of_edges(self, session):
        target_models = [
            ExampleModel(session=session, biz="target1"),
            ExampleModel(session=session, biz="target2"),
            ExampleModel(session=session, biz="target3"),
        ]
        for model in target_models:
            model.save()

        subject_model = ExampleModelWithListOfEdges(session=session, example_id="settest1")
        subject_model.is_about = list([AboutEdge(session=session, object=x) for x in target_models])
        subject_model.save()

        for model in target_models:
            fresh_subject_model = ExampleModelWithListOfEdges.get_all_by_rel(
                session, AboutEdge, model
            )[0]
            assert fresh_subject_model.example_id == subject_model.example_id
            assert len(fresh_subject_model.is_about) == len(target_models)

    def test_edge_list_is_sorted(self, session):
        target_models = [
            ExampleModel(session=session, biz="target1"),
            ExampleModel(session=session, biz="target2"),
            ExampleModel(session=session, biz="target3"),
        ]
        for model in target_models:
            model.save()

        subject_model = ExampleModelWithListOfSortedEdges(session=session, example_id="settest1")
        subject_model.is_about = list(
            [SortedEdge(session=session, object=x, pos=x.biz) for x in target_models]
        )
        subject_model.save()

        fresh_subject_model = ExampleModelWithListOfSortedEdges.get_by(
            session, example_id=subject_model.example_id
        )
        assert [x.pos for x in fresh_subject_model.is_about] == [x.biz for x in target_models]

    def test_lazy_hydration(self, session):
        creation_time = datetime.now().isoformat()
        model1 = ExampleModelWithEdge(session=session, example_id="model1")
        model2 = ExampleModelWithEdge(session=session, example_id="model2")
        model3 = ExampleModelWithEdge(session=session, example_id="model3")
        model3.save()
        is_about = AboutEdge(session=session, object=model3, date_added=creation_time)
        model2.is_about = is_about
        model2.save()

        is_about = AboutEdge(session=session, object=model2, date_added=creation_time)
        model1.is_about = is_about
        model1.save()

        fresh_model = ExampleModelWithEdge.get_by(session, example_id="model1")
        sparse_model2 = fresh_model.is_about.object
        assert sparse_model2.__loaded__ is False

        sparse_model3 = sparse_model2.is_about.object
        assert sparse_model2.__loaded__ is True
        assert sparse_model3.example_id == "model3"

    def test_setting_edges_marks_model_loaded(self, session):
        model = ExampleModelWithEdge(session=session, example_id="model")
        assert model.__loaded__ is False
        is_about = AboutEdge(session=session, object=None)
        model.is_about = is_about
        assert model.__loaded__ is True


class TestBaseModelGetAllMethod:
    def test_dict_data_types_get_all(self, session):
        sample_dict = {"Foo": 1, "Bar": 2}
        test_model1 = ExampleModelWithTypes(
            session=session, id="first model", dict_field=sample_dict
        )
        test_model2 = ExampleModelWithTypes(
            session=session, id="second model", dict_field=sample_dict
        )

        test_model1.dict_field = sample_dict
        test_model1.save()
        test_model2.dict_field = sample_dict
        test_model2.save()

        example_model_records = ExampleModelWithTypes.get_all_by(session)
        assert len(example_model_records) == 2
        assert example_model_records[0].dict_field == sample_dict


class TestBaseModelLoad:
    def test_load_with_dict(self, session):
        sample_dict = {"Foo": 1, "Bar": 2}
        model = ExampleModelWithTypes(session=session, id="a model", dict_field=sample_dict)
        model.save()

        fresh_model = ExampleModelWithTypes(session=session, id="a model")
        assert fresh_model.dict_field is None
        fresh_model.load()

        dict_field = fresh_model.dict_field
        assert isinstance(dict_field, dict)
        assert fresh_model.dict_field == sample_dict


class TestBaseModelSave:
    def test_security_risk_permissions_never_saves_to_neo4j(self, session):
        class __PermissionModel(ExampleModel):
            permissions: List[str] = Field(default=None, exlude=False, repr=True)

        test = __PermissionModel(session=session, biz="unique_record_id_in_neo")
        test.permissions = ["read", "write"]
        test.save()

        fresh_test = __PermissionModel.get_by(session, biz="unique_record_id_in_neo")
        assert fresh_test.biz == "unique_record_id_in_neo"
        assert fresh_test.permissions is None
