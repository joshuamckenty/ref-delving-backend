import functools
import shutil
import tempfile
from os import environ
from pathlib import Path

import pytest
from google.api_core.exceptions import NotFound

from api.models.post import FileStatus, Post, PostFileTooLarge
from api.models.scan import WorkbookScanResult
from api.utils import hash_file_at_path
from engine.delvewb import ENGINE_VERSION, DelveWorkbook
from engine.literals import DELVING_METADATA_SHEET


@pytest.fixture()
def sample_post(session, single_cell_a, fake_delving_user):
    raw_hash = hash_file_at_path(single_cell_a.sheet_path)
    post = Post.create_pending_post(session, fake_delving_user, single_cell_a.filename, raw_hash)
    post._send_local_file_to_storage(raw_hash, single_cell_a.sheet_path)
    return post


@pytest.fixture()
def sample_post_csv(session, sample_csv_a, fake_delving_user):
    raw_hash = hash_file_at_path(sample_csv_a.sheet_path)
    post = Post.create_pending_post(session, fake_delving_user, sample_csv_a.filename, raw_hash)
    post._send_local_file_to_storage(raw_hash, sample_csv_a.sheet_path)
    return post


def test_create_post(session, single_cell_a, fake_delving_user):
    post = None
    with open(single_cell_a.sheet_path, "rb") as file_object:
        post = Post.create_post_from_file(session, file_object,
                                          single_cell_a.filename,
                                          fake_delving_user)
    assert post.post_id
    assert post.owner.user_id == fake_delving_user.user_id
    assert post.filename == single_cell_a.filename
    assert post.ancestor_post_id is None
    assert post.file_size > 1.0


def test_post_gets_ancestor_id_from_raw_file(session, ancestor_a, fake_delving_user):
    post = None
    with open(ancestor_a.sheet_path, "rb") as file_object:
        post = Post.create_post_from_file(session, file_object,
                                          ancestor_a.filename,
                                          fake_delving_user)
    assert post.ancestor_post_id == "AncestorAFixturePostId"


def test_create_pending_post(session, default_delving_user):
    files_metadata = [{"name": "single_cell.a.xlsx", "hash": "sadfiunskdjf23487", "message": "single_cell.a.xlsx description"},
                      {"name": "foo.xlsx", "hash": "7", "message": "foo.xlsx description"}]
    for file_metadata in files_metadata:
        post = Post.create_pending_post(session, default_delving_user, file_metadata["name"], file_metadata["hash"])
        assert post.filename == file_metadata["name"]
        assert post.hash == file_metadata["hash"]
        assert post.owner.user_id == default_delving_user.user_id


def test_process_raw_file(sample_post):
    assert sample_post.file_status == FileStatus.UPLOAD_PENDING.value
    assert sample_post.sheets == []
    assert sample_post.raw_hash == "95cca14d7e123d1876315017ffdc8db9"  # pragma: allowlist secret
    assert sample_post.raw_blob_name == "95cca14d7e123d1876315017ffdc8db9"  # pragma: allowlist secret
    assert sample_post.processed_hash is None
    assert sample_post.processed_blob_name is None

    sample_post.process_raw_file(skip_scan=True)

    assert sample_post.file_status == FileStatus.PROCESSING_COMPLETE.value

    assert sample_post.processed_hash == sample_post.processed_blob_name
    assert sample_post.processed_hash != sample_post.raw_hash

    with sample_post._fetch_file_from_storage(sample_post.processed_blob_name) as (local_path, _, _):
        delvewb = DelveWorkbook(local_path)
        assert DELVING_METADATA_SHEET in delvewb.wb.sheetnames
        assert delvewb.get_engine_version() == ENGINE_VERSION
        assert delvewb.get_metadata_timestamp() is not None
        assert delvewb.get_post_id_metadata() == sample_post.post_id


def test_process_raw_file_scans_original_workbook(session, sample_post: 'Post'):
    assert sample_post.file_status == FileStatus.UPLOAD_PENDING.value

    sample_post.process_raw_file()

    assert sample_post.file_status == FileStatus.PROCESSING_COMPLETE.value

    scan = WorkbookScanResult.get_by_file_hash(session, sample_post.raw_hash)
    assert scan is not None
    assert scan.file_hash == sample_post.raw_hash


def test_process_raw_file_handles_correct_file_types(session, sample_post: 'Post', sample_post_csv: 'Post'):

    for post in [sample_post_csv]:
        assert post.file_status == FileStatus.UPLOAD_PENDING.value

        post.process_raw_file()

        assert post.file_status == FileStatus.PROCESSING_COMPLETE.value

        scan = WorkbookScanResult.get_by_file_hash(session, post.raw_hash)
        assert scan is not None


def test_process_raw_file_corrects_bad_file_types(session, fake_delving_user, sample_csv_a: 'DelveWorkbook', single_cell_a: 'DelveWorkbook'):

    with tempfile.TemporaryDirectory() as temp_dir:

        # copy sample_post to a new file with a csv extension
        fake_csv = Path(temp_dir) / f"{Path(single_cell_a.sheet_path).name}.csv"
        shutil.copyfile(single_cell_a.sheet_path, fake_csv)

        fake_xlsx = Path(temp_dir) / f"{Path(sample_csv_a.sheet_path).name}.xlsx"
        shutil.copyfile(sample_csv_a.sheet_path, fake_xlsx)

        for file in [fake_csv, fake_xlsx]:

            raw_hash = hash_file_at_path(file)
            post = Post.create_pending_post(session, fake_delving_user, file.name, raw_hash)
            post._send_local_file_to_storage(raw_hash, file)

            assert post.file_status == FileStatus.UPLOAD_PENDING.value

            post.process_raw_file()

            assert post.file_status == FileStatus.PROCESSING_COMPLETE.value

            scan = WorkbookScanResult.get_by_file_hash(session, post.raw_hash)
            assert scan is not None


def test_process_raw_file_missing_gives_an_error(session, default_delving_user):
    post = Post.create_pending_post(session, default_delving_user, "single_cell.a.xlsx", 'sadfiunskdjf23487')
    assert post.file_status == FileStatus.UPLOAD_PENDING.value
    post.process_raw_file(skip_scan=True)
    assert post.file_status == FileStatus.ERROR.value


@pytest.fixture()
def reduced_file_limit():
    old_file_limit = environ['MAXIMUM_WORKBOOK_FILE_SIZE_BYTES']
    del environ['MAXIMUM_WORKBOOK_FILE_SIZE_BYTES']
    environ['MAXIMUM_WORKBOOK_FILE_SIZE_BYTES'] = '1'
    yield
    environ['MAXIMUM_WORKBOOK_FILE_SIZE_BYTES'] = old_file_limit


def test_fetch_file_from_storage_checks_size_limit(reduced_file_limit, sample_post):
    with pytest.raises(PostFileTooLarge):
        with sample_post._fetch_file_from_storage(sample_post.raw_blob_name) as (local_path, mime_type, blob):
            pass


def test_file_missing_from_storage_gives_error(sample_post):
    with pytest.raises(NotFound):
        with sample_post._fetch_file_from_storage("not_a_file") as (local_path, mime_type, blob):
            pass


def test_post_comes_with_username_and_picture(session, single_cell_a, default_delving_user):
    with open(single_cell_a.sheet_path, "rb") as file_object:
        post = Post.create_post_from_file(session, file_object,
                                          single_cell_a.filename,
                                          default_delving_user)
    assert post.post_id
    assert post.username == default_delving_user.username
    assert post.owner_picture == default_delving_user.picture


def test_folios(session, basic_folio):
    folio_post = basic_folio.posts[1]
    post = Post.get_by(session, post_id=folio_post.post_id)
    folios = post.folios()

    assert len(folios) == 1
    assert folios[0].folio_id == basic_folio.folio_id
    assert len(folios[0].posts) > 0

# def test_queue_computation_of_anticipated_deltas(session, collab_folio_with_pending_posts):
#     folio_post = collab_folio_with_pending_posts.posts[2]
#     post = Post.get_by(session, post_id=folio_post.post_id)

#     post.queue_computation_of_anticipated_deltas()


def test_copy_post_from_post(session, single_cell_a, default_delving_user, random_delving_user):
    with open(single_cell_a.sheet_path, "rb") as file_object:
        post = Post.create_post_from_file(session, file_object,
                                          single_cell_a.filename,
                                          default_delving_user)

    post_copy = Post.create_post_from_post(session, post, random_delving_user)
    assert post_copy.filename == post.filename
    assert post_copy.owner.user_id == random_delving_user.user_id
    assert post_copy.file_status == post.file_status
    assert len(post_copy.sheets) == len(post.sheets)


def test_create_post_from_file_supports_csv(session, default_delving_user):
    with open('./fixtures/csv/sample_csv.a.csv', 'rb') as csvfile:
        post = Post.create_post_from_file(session, csvfile, 'sample_csv.a.csv', default_delving_user)

    assert post.file_status == FileStatus.PROCESSING_COMPLETE.value

    with post._fetch_file_from_storage(post.processed_blob_name) as (processed_file_path, _, _):
        delvewb = DelveWorkbook(processed_file_path)
        assert DELVING_METADATA_SHEET in delvewb.wb.sheetnames
        assert delvewb.get_engine_version() == ENGINE_VERSION
        assert delvewb.get_metadata_timestamp() is not None
        assert delvewb.get_post_id_metadata() == post.post_id
