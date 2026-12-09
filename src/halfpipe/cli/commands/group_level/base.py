# -*- coding: utf-8 -*-
# emacs: -*- mode: python; py-indent-offset: 4; indent-tabs-mode: nil -*-
# vi: set ft=python sts=4 ts=4 sw=4 et:

from typing import TypeVar

from ....model.contrast import ModelContrastSchema
from ....model.filter import FilterSchema
from ....model.variable import VariableSchema

ImageValue = TypeVar("ImageValue")


def select_effect_image(images: dict[str, ImageValue]) -> None:
    # Select one measure for the whole model. Never fill a missing fALFF map with ALFF.
    for key in ("falff", "alff", "reho"):
        if key in images:
            images["effect"] = images.pop(key)
            if key == "falff" and "falff_mask" in images:
                images["mask"] = images.pop("falff_mask")
            return


variable_schema = VariableSchema()
contrast_schema = ModelContrastSchema()
filter_schema = FilterSchema()
