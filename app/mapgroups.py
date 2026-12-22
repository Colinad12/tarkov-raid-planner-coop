"""Combines map variants into one selectable map.

BREAKS ON PATCHES FIRST: new maps or variants show up in the data as map ids of their own.
An objective that can be done on both Ground Zero variants names both ids. The groups
below are derived from the shared map lists of the objectives (see docs/api.md).
Unknown maps automatically form a group of their own, so nothing gets lost.
"""

# Group key -> normalizedName of the variants. The first variant provides the display name.
GROUPS = {
    "factory": ["factory", "night-factory"],
    "ground-zero": ["ground-zero", "ground-zero-21", "ground-zero-tutorial"],
    "the-lab": ["the-lab", "the-lab-dark"],
}

# Not playable or tutorial only: does not appear in the map choices.
HIDDEN = {"ground-zero-tutorial"}

_VARIANT_TO_GROUP = {variant: key for key, variants in GROUPS.items() for variant in variants}


def group_key(normalized_name):
    return _VARIANT_TO_GROUP.get(normalized_name, normalized_name)
