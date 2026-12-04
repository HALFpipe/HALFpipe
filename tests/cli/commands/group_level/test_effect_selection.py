from pathlib import Path

import pytest

from halfpipe.cli.commands.group_level.aggregate import map_fixed_effects_aggregate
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


@pytest.mark.parametrize("measure", ["alff", "falff"])
def test_select_effect_image_uses_measure_mask(measure: str) -> None:
    images = {
        measure: [Path(f"{measure}.nii.gz")],
        "mask": [Path("mask.nii.gz")],
        "falff_mask": [Path("falff_mask.nii.gz")],
    }

    select_effect_image(images)

    expected = "falff_mask.nii.gz" if measure == "falff" else "mask.nii.gz"
    assert images["mask"] == [Path(expected)]



def test_fixed_effects_falff_requires_variance() -> None:
    with pytest.raises(ValueError, match="Cannot aggregate fALFF across runs or sessions"):
        map_fixed_effects_aggregate({"images": {"falff": [Path("run-1.nii.gz"), Path("run-2.nii.gz")]}})
