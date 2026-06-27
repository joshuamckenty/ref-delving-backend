import json
from copy import deepcopy

import pytest

from api.models.delta_record import DeltaRecord
from api.models.edges import LeftEdge, RightEdge
from api.models.folio import PROVENANCE_GENERATED, Folio
from api.models.post import POST_STATUS_PENDING
from api.models.review import (CHANGESET_KEY_DELVING_WB_LEVEL, Review)
from api.models.user import ROLES
from api.test.helpers import (create_post_from_delve_workbook, force_add_collaborator)


@pytest.mark.skip(reason="Reviews have been turned off indefinitely")
def test_review_model_has_changesets(session, collab_folio_with_pending_posts):
    left_post = collab_folio_with_pending_posts.posts[1]
    owners_right_post = collab_folio_with_pending_posts.posts[2]
    owners_delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, owners_right_post.post_id)
    owners_delta.calculate()

    contributed_right_post = collab_folio_with_pending_posts.pending_posts[0]
    contributor_delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, contributed_right_post.post_id)
    contributor_delta.calculate()

    review = Review(session=session, folio_id=collab_folio_with_pending_posts.folio_id)
    review.left_delta_rel = LeftEdge(session=session, object=owners_delta)
    review.right_delta_rel = RightEdge(session=session, object=contributor_delta)
    review.calculate()
    review.save()

    fresh_review = Review.get_by(session, review_id=review.review_id)
    assert len(fresh_review.changesets) > 0
    changeset = fresh_review.changesets["Sheet1"]
    assert len(changeset["changes"]) > 0
    assert len(changeset["context"]) > 0
    for key, change in changeset["changes"].items():
        assert "left" in change or "right" in change
    # pprint(fresh_review.dict(), indent=4)


@pytest.mark.skip(reason="Reviews have been turned off indefinitely")
def test_review_model_has_multisheet_changes(session, collab_folio_with_pending_multisheet_posts):
    left_post = collab_folio_with_pending_multisheet_posts.posts[1]
    owners_right_post = collab_folio_with_pending_multisheet_posts.posts[2]
    owners_delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, owners_right_post.post_id)
    owners_delta.calculate()

    contributed_right_post = collab_folio_with_pending_multisheet_posts.pending_posts[0]
    contributor_delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, contributed_right_post.post_id)
    contributor_delta.calculate()

    review = Review(session=session, folio_id=collab_folio_with_pending_multisheet_posts.folio_id)
    review.left_delta_rel = LeftEdge(session=session, object=owners_delta)
    review.right_delta_rel = RightEdge(session=session, object=contributor_delta)
    review.calculate()
    review.save()

    fresh_review = Review.get_by(session, review_id=review.review_id)
    assert len(fresh_review.changesets.keys()) == 5
    assert "Sheet1" in fresh_review.changesets
    assert fresh_review.changesets["Sheet1"]["action"] == "changed"

    assert "Other Stuff" in fresh_review.changesets
    assert fresh_review.changesets["Other Stuff"]["action"] == "deleted"
    other_stuff = fresh_review.changesets[CHANGESET_KEY_DELVING_WB_LEVEL]["changes"]["sheet://Other Stuff"]
    assert other_stuff["status"] == "UNREVIEWED"
    assert other_stuff["left"]["action"] == "deleted"
    assert other_stuff["left"]["target"] == "sheet://Other Stuff"
    assert other_stuff["left"]["sheet_name"] == "Other Stuff"
    assert other_stuff["right"]["action"] == "changed"
    assert other_stuff["right"]["target"] == "sheet://Other Stuff"
    assert other_stuff["right"]["sheet_name"] == "Other Stuff"
    assert other_stuff["is_conflict"] is True

    assert "Renamed Other Stuff" in fresh_review.changesets
    assert fresh_review.changesets["Renamed Other Stuff"]["action"] == "added"
    renamed_other_stuff = fresh_review.changesets[CHANGESET_KEY_DELVING_WB_LEVEL]["changes"]["sheet://Renamed Other Stuff"]
    assert renamed_other_stuff["status"] == "UNREVIEWED"
    assert renamed_other_stuff["left"]["action"] == "added"
    assert renamed_other_stuff["left"]["target"] == "sheet://Renamed Other Stuff"
    assert renamed_other_stuff["left"]["sheet_name"] == "Renamed Other Stuff"

    assert "Sheet will be deleted" in fresh_review.changesets
    assert fresh_review.changesets["Sheet will be deleted"]["action"] == "deleted"
    deleted_sheet = fresh_review.changesets[CHANGESET_KEY_DELVING_WB_LEVEL]["changes"]["sheet://Sheet will be deleted"]
    assert deleted_sheet["status"] == "UNREVIEWED"
    assert deleted_sheet["left"]["action"] == "deleted"
    assert deleted_sheet["left"]["target"] == "sheet://Sheet will be deleted"
    assert deleted_sheet["left"]["sheet_name"] == "Sheet will be deleted"


@pytest.mark.skip(reason="Reviews have been turned off indefinitely")
def test_deleted_sheet_conflicts(session, review_multisheet_a, review_multisheet_b1, review_multisheet_b2, default_delving_user, random_delving_user):
    base_workbook = review_multisheet_a
    owners_changes = review_multisheet_b1
    contributers_changes = review_multisheet_b2

    # create base post
    first_post = create_post_from_delve_workbook(session, base_workbook, default_delving_user)
    folio = Folio.create_folio(session, default_delving_user, "resolve sheet conflicts")
    folio.claim_post(first_post)
    # create owners change based on base post
    owners_update = create_post_from_delve_workbook(session, owners_changes, default_delving_user)
    owners_update.save()
    folio.claim_post(owners_update)

    # add a contributor
    force_add_collaborator(folio, random_delving_user, ROLES.CONTRIBUTOR)

    # create contributers change based on base post
    contributors_update = create_post_from_delve_workbook(session, contributers_changes, random_delving_user)
    contributors_update.save()
    folio.claim_post(contributors_update)

    folio.load()

    # create owners delta between owners_changes and base_workbook
    owners_delta = DeltaRecord.get_or_create_by_post_ids(session, first_post.post_id, owners_update.post_id)
    owners_delta.calculate()
    changed_sheet = next((item for item in owners_delta.changesets if item["target"] == "Sheet will be deleted"))
    assert changed_sheet["action"] == "added"

    # create contributors delta between contributors_changes and base_workbook
    contributor_delta = DeltaRecord.get_or_create_by_post_ids(session, first_post.post_id, contributors_update.post_id)
    contributor_delta.calculate()
    renamed_sheet = next((item for item in contributor_delta.changesets if item["target"] == "Renamed Other Stuff"))
    assert renamed_sheet["action"] == "added"
    removed_sheet = next((item for item in contributor_delta.changesets if item["target"] == "Other Stuff"))
    assert removed_sheet["action"] == "deleted"

    # create review
    review = Review(session=session, folio_id=folio.folio_id)
    review.left_delta_rel = LeftEdge(session=session, object=owners_delta)
    review.right_delta_rel = RightEdge(session=session, object=contributor_delta)
    review.calculate()
    review.save()

    sheet_level_changes = review.changesets[CHANGESET_KEY_DELVING_WB_LEVEL]["changes"]

    # assert "Sheet will be deleted" left action is added (Not anymore, we should be copying the sheet and exluding it from the review)
    # assert "sheet://Sheet will be deleted" in sheet_level_changes
    # assert sheet_level_changes["sheet://Sheet will be deleted"]["left"]["action"] == "added"

    # sheet "Renamed Other Stuff" should show as added
    assert "sheet://Renamed Other Stuff" in sheet_level_changes
    assert sheet_level_changes["sheet://Renamed Other Stuff"]["right"]["action"] == "added"

    # sheet "Other Stuff" should show as deleted
    assert "sheet://Other Stuff" in sheet_level_changes
    assert sheet_level_changes["sheet://Other Stuff"]["right"]["action"] == "deleted"


@pytest.mark.skip(reason="Reviews have been turned off indefinitely")
def test_rejected_sheet_level_changes_dont_get_applied(session, review_multisheet_a, review_multisheet_b1, review_multisheet_b2, default_delving_user, random_delving_user):
    base_workbook = review_multisheet_a
    owners_changes = review_multisheet_b1
    contributers_changes = review_multisheet_b2

    # create base post
    first_post = create_post_from_delve_workbook(session, base_workbook, default_delving_user)
    folio = Folio.create_folio(session, default_delving_user, "resolve sheet conflicts")
    folio.claim_post(first_post)
    # create owners change based on base post
    owners_update = create_post_from_delve_workbook(session, owners_changes, default_delving_user)
    owners_update.save()
    folio.claim_post(owners_update)

    # add a contributor
    force_add_collaborator(folio, random_delving_user, ROLES.CONTRIBUTOR)

    # create contributers change based on base post
    contributors_update = create_post_from_delve_workbook(session, contributers_changes, random_delving_user)
    contributors_update.save()
    folio.claim_post(contributors_update)

    folio.load()

    # create owners delta between owners_changes and base_workbook
    owners_delta = DeltaRecord.get_or_create_by_post_ids(session, first_post.post_id, owners_update.post_id)
    owners_delta.calculate()
    changed_sheet = next((item for item in owners_delta.changesets if item["target"] == "Sheet will be deleted"))
    assert changed_sheet["action"] == "added"

    # create contributors delta between contributors_changes and base_workbook
    contributor_delta = DeltaRecord.get_or_create_by_post_ids(session, first_post.post_id, contributors_update.post_id)
    contributor_delta.calculate()
    renamed_sheet = next((item for item in contributor_delta.changesets if item["target"] == "Renamed Other Stuff"))
    assert renamed_sheet["action"] == "added"
    removed_sheet = next((item for item in contributor_delta.changesets if item["target"] == "Other Stuff"))
    assert removed_sheet["action"] == "deleted"

    # create review
    review = Review(session=session, folio_id=folio.folio_id)
    review.left_delta_rel = LeftEdge(session=session, object=owners_delta)
    review.right_delta_rel = RightEdge(session=session, object=contributor_delta)
    review.calculate()

    assert review.changesets[CHANGESET_KEY_DELVING_WB_LEVEL]["changes"]["sheet://Other Stuff"]["status"] == "UNREVIEWED"
    # Accept all other changes so that the review can be completed
    for changeset in review.changesets.values():
        if "changes" in changeset:
            for change in changeset["changes"].values():
                change['final'] = change['right'] if 'right' in change else change['left']
                change['status'] = 'ACCEPTED'
    review.save()
    assert review.changesets[CHANGESET_KEY_DELVING_WB_LEVEL]["changes"]["sheet://Other Stuff"]["status"] == "ACCEPTED"

    sheets_to_check = [('sheet://Other Stuff', 'deleted'), ('sheet://Renamed Other Stuff', 'added')]
    rejected_decisions = deepcopy(review.changesets[CHANGESET_KEY_DELVING_WB_LEVEL])

    # reject "Other Stuff"'s deletion and "Renamed other stuff"'s addition
    for target, action in sheets_to_check:
        assert rejected_decisions["changes"][target]["right"]["action"] == action
        rejected_decisions["changes"][target]["status"] = "REJECTED"
        rejected_decisions["changes"][target]["status"] = "REJECTED"
        assert rejected_decisions["changes"][target]["status"] == "REJECTED"

    review.add_decision({CHANGESET_KEY_DELVING_WB_LEVEL: rejected_decisions})

    # check review changesets and assert that "Other Stuff" status is rejected
    for target, action in sheets_to_check:
        assert review.changesets[CHANGESET_KEY_DELVING_WB_LEVEL]["changes"][target]["status"] == "REJECTED"

    merged_post = review.apply_review()

    assert 'Renamed Other Stuff' not in [sheet['target'] for sheet in merged_post.sheets]

    assert 'Other Stuff' in [sheet['target'] for sheet in merged_post.sheets]
    other_stuff_sheet = next((sheet for sheet in merged_post.sheets if sheet['target'] == "Other Stuff"))
    owners_other_stuff_sheet = next((sheet for sheet in owners_update.sheets if sheet['target'] == "Other Stuff"))

    assert json.dumps(other_stuff_sheet) == json.dumps(owners_other_stuff_sheet)

# WIP: pending wb level conflicts. Deprecated due to replacing cell level changes on sheet level changes with context cells intead
# def test_review_sheet_changes_includes_cell_changes(session, review_multisheet_a, review_multisheet_b1, review_multisheet_b2, default_delving_user, random_delving_user):

#     common_ancestor = create_post_from_delve_workbook(session, review_multisheet_a, default_delving_user)
#     folio = Folio.create_folio(session, default_delving_user, common_ancestor, review_multisheet_a.filename)

#     force_add_collaborator(folio, random_delving_user, ROLES.CONTRIBUTOR)

#     owners_update = create_post_from_delve_workbook(session, review_multisheet_b1, default_delving_user)
#     owners_update.ancestor_post_id = common_ancestor.post_id
#     owners_update.save()
#     folio.claim_post(owners_update)

#     owners_delta = DeltaRecord.get_or_create_by_post_ids(session, common_ancestor.post_id, owners_update.post_id)
#     owners_delta.calculate()

#     contributors_update = create_post_from_delve_workbook(session, review_multisheet_b2, random_delving_user)
#     contributors_update.ancestor_post_id = common_ancestor.post_id
#     contributors_update.save()
#     folio.claim_post(contributors_update, status=POST_STATUS_PENDING)

#     contributor_delta = DeltaRecord.get_or_create_by_post_ids(session, common_ancestor.post_id, contributors_update.post_id)
#     contributor_delta.calculate()

#     review = Review(session=session, folio_id=folio.folio_id)
#     review.left_delta_rel = LeftEdge(session=session, object=owners_delta)
#     review.right_delta_rel = RightEdge(session=session, object=contributor_delta)
#     review.save()
#     review.calculate()

#     added_sheet_changeset = review.changesets["Renamed Other Stuff"]
#     assert len(added_sheet_changeset["changes"]) == 3
#     assert added_sheet_changeset["changes"]['cell://B3']['right']['action'] == 'added'
#     assert added_sheet_changeset["changes"]['cell://B3']['right']['new_value'].replace("%20", " ") == 'This is my base'

#     deleted_sheet_changeset = review.changesets["Other Stuff"]
#     assert len(deleted_sheet_changeset["changes"]) == 3
#     assert deleted_sheet_changeset["changes"]['cell://B3']['right']['action'] == 'deleted'
#     assert deleted_sheet_changeset["changes"]['cell://B3']['right']['old_value'].replace("%20", " ") == 'This is my base'

#     added_sheet_from_owner_changeset = review.changesets["Sheet will be deleted"]
#     assert len(added_sheet_from_owner_changeset["changes"]) == 1
#     assert added_sheet_from_owner_changeset["changes"]['cell://B6']['left']['action'] == 'added'


@pytest.mark.skip(reason="Reviews have been turned off indefinitely")
def test_review_sheet_changes_includes_cell_changes_as_context(session, review_multisheet_a, review_multisheet_b1, review_multisheet_b2, default_delving_user, random_delving_user):

    common_ancestor = create_post_from_delve_workbook(session, review_multisheet_a, default_delving_user)
    folio = Folio.create_folio(session, default_delving_user, review_multisheet_a.filename)
    folio.claim_post(common_ancestor)
    force_add_collaborator(folio, random_delving_user, ROLES.CONTRIBUTOR)

    owners_update = create_post_from_delve_workbook(session, review_multisheet_b1, default_delving_user)
    owners_update.ancestor_post_id = common_ancestor.post_id
    owners_update.save()
    folio.claim_post(owners_update)

    owners_delta = DeltaRecord.get_or_create_by_post_ids(session, common_ancestor.post_id, owners_update.post_id)
    owners_delta.calculate()

    contributors_update = create_post_from_delve_workbook(session, review_multisheet_b2, random_delving_user)
    contributors_update.ancestor_post_id = common_ancestor.post_id
    contributors_update.save()
    folio.claim_post(contributors_update, status=POST_STATUS_PENDING)

    contributor_delta = DeltaRecord.get_or_create_by_post_ids(session, common_ancestor.post_id, contributors_update.post_id)
    contributor_delta.calculate()

    review = Review(session=session, folio_id=folio.folio_id)
    review.left_delta_rel = LeftEdge(session=session, object=owners_delta)
    review.right_delta_rel = RightEdge(session=session, object=contributor_delta)
    review.save()
    review.calculate()

    added_sheet_changeset = review.changesets["Renamed Other Stuff"]
    assert len(added_sheet_changeset["changes"]) == 0
    assert len(added_sheet_changeset["context"]) == 10
    assert added_sheet_changeset["context"]['cell://B3']['action'] == 'context'
    assert added_sheet_changeset["context"]['cell://B3']['value'].replace("%20", " ") == 'This is my base'

    deleted_sheet_changeset = review.changesets["Other Stuff"]
    assert deleted_sheet_changeset["context"]['cell://B3']['action'] == 'context'
    assert deleted_sheet_changeset["context"]['cell://B3']['value'].replace("%20", " ") == 'This is my base'

    added_sheet_from_owner_changeset = review.changesets["Sheet will be deleted"]
    assert len(added_sheet_from_owner_changeset["context"]) == 12
    assert added_sheet_from_owner_changeset["context"]['cell://B6']['action'] == 'context'


@pytest.mark.skip(reason="Reviews have been turned off indefinitely")
def test_apply_review_creates_generated_arc_to_new_post(simple_review, collab_folio_with_pending_posts):
    simple_review.apply_review()
    collab_folio_with_pending_posts.load()
    merged_post = collab_folio_with_pending_posts.posts[3]

    assert simple_review.generated_post_rel.object.post_id == merged_post.post_id


@pytest.mark.skip(reason="Reviews have been turned off indefinitely")
def test_get_review_by_proposed_post(session, simple_review, collab_folio_with_pending_posts):
    proposed_post = collab_folio_with_pending_posts.pending_posts[0]
    review = Review.get_by_proposed_post(session, post_id=proposed_post.post_id)[0]
    assert review.review_id == simple_review.review_id


@pytest.mark.skip(reason="Reviews have been turned off indefinitely")
def test_merged_posts_provenance_is_generated(collab_folio_with_pending_posts, simple_review):
    simple_review.apply_review()
    collab_folio_with_pending_posts.load()
    merged_post = collab_folio_with_pending_posts.posts[3]
    assert merged_post.provenance == PROVENANCE_GENERATED
