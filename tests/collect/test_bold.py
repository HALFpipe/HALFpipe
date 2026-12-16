# -*- coding: utf-8 -*-
# emacs: -*- mode: python; py-indent-offset: 4; indent-tabs-mode: nil -*-
# vi: set ft=python sts=4 ts=4 sw=4 et:

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import nibabel as nib
import numpy as np
import pytest

from halfpipe.collect.bold import collect_bold_files
from halfpipe.ingest.database import Database
from halfpipe.model.file.base import File
from halfpipe.model.spec import Spec


@dataclass
class MockFactory:
    source_files: set[str]


def mock_fillmetadata(key, filepaths) -> bool:
    return True


def test_collect_bold_files(tmp_path: Path) -> None:
    image_path_a = str(tmp_path / "a.nii.gz")
    image_path_b = str(tmp_path / "b.nii.gz")
    image_path_t1w = str(tmp_path / "t1w.nii.gz")

    image = nib.nifti1.Nifti1Image(np.zeros((64, 64, 64, 3)), np.eye(4))
    nib.save(image, image_path_a)
    image = nib.nifti1.Nifti1Image(np.zeros((64, 64, 64, 2)), np.eye(4))
    nib.save(image, image_path_b)
    image = nib.nifti1.Nifti1Image(np.zeros((64, 64, 64)), np.eye(4))
    nib.save(image, image_path_t1w)

    post_processing_factory = MockFactory({image_path_a})
    feature_factory = MockFactory({image_path_b})

    empty_spec = Spec(datetime.now(), list())
    database = Database(empty_spec)
    database.fillmetadata = mock_fillmetadata  # type: ignore

    database.index(File(path=image_path_t1w, datatype="anat", suffix="T1w", tags=dict(sub="01"), extension=".nii.gz"))

    # Create a duplicate file
    func_file_base: dict[str, str] = dict(datatype="func", suffix="bold", extension=".nii.gz")
    database.index(File(path=image_path_a, **func_file_base, tags=dict(sub="01", task="rest")))
    database.index(File(path=image_path_b, **func_file_base, tags=dict(sub="01", task="rest")))

    bold_file_paths_dict: dict[str, list[str]] = collect_bold_files(database, post_processing_factory, feature_factory)  # type: ignore

    # Ensure that the duplicate was removed
    assert len(bold_file_paths_dict) == 1
    assert image_path_a in bold_file_paths_dict


def make_multi_echo_database(tmp_path: Path) -> tuple[Database, dict[str, float]]:
    """Create a database with a T1w image, to which echoes can be added with
    `add_echoes`. Echo times are looked up in the returned dictionary, because
    files that are indexed directly have no metadata to read them from."""
    database = Database(Spec(datetime.now(), list()))
    database.fillmetadata = mock_fillmetadata  # type: ignore

    echo_times: dict[str, float] = dict()
    database.metadata = lambda path, key: echo_times.get(path) if key == "echo_time" else None  # type: ignore

    image_path_t1w = str(tmp_path / "t1w.nii.gz")
    nib.save(nib.nifti1.Nifti1Image(np.zeros((8, 8, 8)), np.eye(4)), image_path_t1w)
    database.index(File(path=image_path_t1w, datatype="anat", suffix="T1w", tags=dict(sub="01"), extension=".nii.gz"))

    return database, echo_times


def add_echoes(
    database: Database,
    echo_times: dict[str, float],
    tmp_path: Path,
    times: list[float | None],
    run: str = "1",
    volume_counts: list[int] | None = None,
) -> list[str]:
    """Add the echoes of one run, with the given echo times and volume counts."""
    if volume_counts is None:
        volume_counts = [3] * len(times)
    echo_paths: list[str] = list()
    for i, (echo_time, volume_count) in enumerate(zip(times, volume_counts, strict=True), start=1):
        echo_path = str(tmp_path / f"run-{run}_echo-{i}.nii.gz")
        nib.save(nib.nifti1.Nifti1Image(np.zeros((8, 8, 8, volume_count)), np.eye(4)), echo_path)
        tags = dict(sub="01", task="rest", run=run, echo=str(i))
        database.index(File(path=echo_path, datatype="func", suffix="bold", extension=".nii.gz", tags=tags))
        if echo_time is not None:
            echo_times[echo_path] = echo_time
        echo_paths.append(echo_path)
    return echo_paths


def test_collect_bold_files_multi_echo(tmp_path: Path) -> None:
    database, echo_times = make_multi_echo_database(tmp_path)
    # Echo numbers out of order with echo times, to check that echoes are sorted by echo time
    echo_paths = add_echoes(database, echo_times, tmp_path, [0.044, 0.012, 0.060, 0.028])

    bold_file_paths_dict = collect_bold_files(database, MockFactory(set(echo_paths)), MockFactory(set()))  # type: ignore

    # One run, keyed by the echo with the shortest echo time, that lists all
    # echoes and the T1w image once each
    assert list(bold_file_paths_dict.keys()) == [echo_paths[1]]
    associated_file_paths = bold_file_paths_dict[echo_paths[1]]
    assert sorted(associated_file_paths) == sorted([*echo_paths, str(tmp_path / "t1w.nii.gz")])


def test_collect_bold_files_single_echo_with_echo_tag(tmp_path: Path) -> None:
    database, echo_times = make_multi_echo_database(tmp_path)
    echo_paths = add_echoes(database, echo_times, tmp_path, [0.030])

    bold_file_paths_dict = collect_bold_files(database, MockFactory(set(echo_paths)), MockFactory(set()))  # type: ignore

    assert list(bold_file_paths_dict.keys()) == echo_paths


@pytest.mark.parametrize(
    "times, volume_counts, reason",
    [
        ([0.012, 0.035], None, "does not support runs with fewer than 3 echoes"),
        ([0.012, None, 0.044], None, "echo time is missing"),
        ([0.012, 0.028, 0.044], [3, 3, 2], "different image dimensions"),
    ],
)
def test_collect_bold_files_multi_echo_excluded(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, times: list[float | None], volume_counts: list[int] | None, reason: str
) -> None:
    database, echo_times = make_multi_echo_database(tmp_path)
    echo_paths = add_echoes(database, echo_times, tmp_path, times, volume_counts=volume_counts)

    bold_file_paths_dict = collect_bold_files(database, MockFactory(set(echo_paths)), MockFactory(set()))  # type: ignore

    assert bold_file_paths_dict == dict()
    assert reason in caplog.text
    assert "may be missing" not in caplog.text


def test_collect_bold_files_multi_echo_missing_file(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    database, echo_times = make_multi_echo_database(tmp_path)
    complete_run = add_echoes(database, echo_times, tmp_path, [0.012, 0.028, 0.044], run="1")
    incomplete_run = add_echoes(database, echo_times, tmp_path, [0.012, 0.028], run="2")

    bold_file_paths = set(complete_run + incomplete_run)
    bold_file_paths_dict = collect_bold_files(database, MockFactory(bold_file_paths), MockFactory(set()))  # type: ignore

    # The complete run is kept, and the warning about the other run suggests a missing file
    assert list(bold_file_paths_dict.keys()) == [complete_run[0]]
    assert "Other runs have 3 echoes, so an echo file may be missing" in caplog.text
