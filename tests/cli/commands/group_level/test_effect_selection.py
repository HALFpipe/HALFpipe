from pathlib import Path

import pytest

from halfpipe.cli.commands.group_level.base import select_effect_image


@pytest.mark.parametrize(
    ("measures", "expected"),
    [
        (("alff", "falff"), "falff"),
        (("falff", "alff"), "falff"),
        (("alff",), "alff"),
        (("falff",), "falff"),
        (("reho",), "reho"),
        (("effect",), "effect"),
    ],
)
def test_select_effect_image(measures: tuple[str, ...], expected: str) -> None:
    mask = [Path("mask.nii.gz")]
    images = {measure: [Path(f"{measure}.nii.gz")] for measure in measures}
    images["mask"] = mask

    select_effect_image(images)

    assert images["effect"] == [Path(f"{expected}.nii.gz")]
    assert images["mask"] is mask
