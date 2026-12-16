# -*- coding: utf-8 -*-
# emacs: -*- mode: python; py-indent-offset: 4; indent-tabs-mode: nil -*-
# vi: set ft=python sts=4 ts=4 sw=4 et:

from collections import defaultdict

import nibabel as nib

from ..ingest.bids import BidsDatabase
from ..ingest.database import Database
from ..logging import logger
from ..utils.image import nvol
from ..workflows.features.factory import FeatureFactory
from ..workflows.post_processing.factory import PostProcessingFactory
from .associations import associations
from .fmap import collect_fieldmaps


def collect_bold_files(
    database: Database, post_processing_factory: PostProcessingFactory, feature_factory: FeatureFactory
) -> dict[str, list[str]]:
    # Find all bold files
    bold_file_paths: set[str] = post_processing_factory.source_files | feature_factory.source_files
    bold_file_paths_dict: dict[str, list[str]] = dict()

    # Find associated files
    for bold_file_path in bold_file_paths:
        sub = database.tagval(bold_file_path, "sub")
        if sub is None:
            raise ValueError(f'Could not find "sub" tag for "{bold_file_path}"')

        t1ws = associations(
            database,
            database.tags(bold_file_path),
            datatype="anat",
            sub=sub,
        )
        if t1ws is None:  # Remove bold files without T1w
            continue

        associated_file_paths = [bold_file_path, *t1ws]

        fmaps = collect_fieldmaps(database, bold_file_path)
        if fmaps is not None:
            associated_file_paths.extend(fmaps)  # Add all fmaps for now, filter later

        sbrefs = associations(
            database,
            database.tags(bold_file_path),
            datatype="func",
            suffix="sbref",
            sub=sub,
        )
        if sbrefs is not None:
            associated_file_paths.extend(sbrefs)

        bold_file_paths_dict[bold_file_path] = associated_file_paths

    bold_file_paths &= bold_file_paths_dict.keys()

    # Check for duplicate tags by converting to BIDS path as this contains all tags by definition
    bids_dict: dict[str, set[str]] = defaultdict(set)
    for bold_file_path in bold_file_paths:
        bids_path: str | None = None
        try:
            bids_database = BidsDatabase(database)
            bids_database.put(bold_file_path)
            bids_path = bids_database.to_bids(bold_file_path)
        except ValueError as e:
            logger.debug(f'Could convert "{bold_file_path}" to BIDS', exc_info=e)
            continue
        assert bids_path is not None
        bids_dict[bids_path].add(bold_file_path)

    for bold_file_pathset in bids_dict.values():
        if len(bold_file_pathset) == 1:
            continue

        # Remove duplicates by scan length
        # This is a heuristic based on the idea that duplicate scans may be
        # scans that were cancelled or had technical difficulties and therefore
        # had to be restarted

        nvol_dict = {bold_file_path: nvol(bold_file_path) for bold_file_path in bold_file_pathset}
        max_nvol = max(nvol_dict.values())
        selected = set(bold_file_path for bold_file_path, nvol in nvol_dict.items() if nvol == max_nvol)

        # If the heuristic above doesn't work, we just choose the alphabetically
        # last one

        if len(selected) > 1:
            last = sorted(selected)[-1]
            selected = set([last])

        (selected_bold_file_path,) = selected

        # Log what happened
        message_strs = [f'Found {len(bold_file_pathset) - 1:d} file with identical tags to {selected_bold_file_path}":']

        bold_file_path = next(iter(bold_file_pathset))
        for bold_file_path in bold_file_pathset:
            if bold_file_path != selected_bold_file_path:
                message_strs.append(f'Excluding file "{bold_file_path}"')

        if nvol_dict[bold_file_path] < max_nvol:
            message_strs.append("Decision criterion was: Image with the longest duration")
        else:
            message_strs.append("Decision criterion was: Last image when sorting alphabetically")

        logger.warning("\n".join(message_strs))

        # Remove excluded files
        for bold_file_path in bold_file_pathset:
            if bold_file_path != selected_bold_file_path:
                del bold_file_paths_dict[bold_file_path]

    merge_echoes(database, bold_file_paths_dict)

    return bold_file_paths_dict


# fMRIPrep combines the echoes of a run only if there are at least three
min_echo_count = 3


def merge_echoes(database: Database, bold_file_paths_dict: dict[str, list[str]]) -> None:
    """Replace the entries for the echoes of a multi-echo run with one entry.

    Files are echoes of the same run if they have an "echo" tag and all their
    other tags are the same. The entry for the run is keyed by the echo with the
    shortest echo time, because fMRIPrep names the run's workflow after it and
    also uses it to look up field maps. The entry lists all echoes, so that they
    are all passed to fMRIPrep, which then combines them.

    Runs that cannot be combined are removed, and a warning explains why.
    """
    echoes_by_run: dict[frozenset[tuple[str, str]], list[str]] = defaultdict(list)
    for bold_file_path in bold_file_paths_dict.keys():
        tags = database.tags(bold_file_path) or dict()
        if "echo" in tags:
            run_tags = frozenset((entity, value) for entity, value in tags.items() if entity != "echo")
            echoes_by_run[run_tags].append(bold_file_path)

    max_echo_count = max(map(len, echoes_by_run.values()), default=0)

    for echo_paths in echoes_by_run.values():
        if len(echo_paths) == 1:
            continue  # A single echo is processed like single-echo data

        database.fillmetadata("echo_time", echo_paths)
        echo_times = {echo_path: database.metadata(echo_path, "echo_time") for echo_path in echo_paths}
        shapes = {nib.nifti1.load(echo_path).shape for echo_path in echo_paths}

        if len(echo_paths) < min_echo_count:
            # There is no established method to combine two echoes, and fMRIPrep
            # does not support it. How HALFpipe should handle two-echo data is an
            # open question for the maintainers, so these runs are left out for now
            reason = (
                f"HALFpipe does not support runs with fewer than {min_echo_count:d} echoes yet. "
                "To process one of the echoes as single-echo data, "
                "change the file pattern of the BOLD files so that it only matches that echo."
            )
            if max_echo_count >= min_echo_count:
                reason += f" Other runs have {max_echo_count:d} echoes, so an echo file may be missing for this run."
        elif None in echo_times.values():
            reason = "The echo time is missing for at least one of the echoes."
        elif len(shapes) > 1:
            # The echoes are combined voxel by voxel, so their images must have the same dimensions
            reason = "The echoes have different image dimensions."
        else:
            # Fold the other echoes and their associated files into the entry of the first echo
            first_echo_path, *other_echo_paths = sorted(echo_paths, key=echo_times.__getitem__)
            for echo_path in other_echo_paths:
                bold_file_paths_dict[first_echo_path].extend(bold_file_paths_dict.pop(echo_path))
            bold_file_paths_dict[first_echo_path] = list(dict.fromkeys(bold_file_paths_dict[first_echo_path]))
            continue

        logger.warning("\n".join(["Excluding the multi-echo run with the files:", *sorted(echo_paths), reason]))
        for echo_path in echo_paths:
            del bold_file_paths_dict[echo_path]
