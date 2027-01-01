"""The order of the fields in a printed reply. Callers cut a long line, so what they must not
miss stands before the lists that grow with the model."""

LEAD = (
    "path",
    "name",
    "ok",
    "issues",
    "problems",
    "fixes",
    "note",
    "notes",
    "totals",
    "next",
    "hint",
    "helpers",
    "worst",
    "worse",
    "breaks",
)
# What the caller's own `exec` script returned.
UNTOUCHED = ("result",)


def lead_first(value: object) -> object:
    """The same reply with the fields of LEAD first, inside its lists too."""
    if isinstance(value, list):
        return [lead_first(item) for item in value]
    if not isinstance(value, dict):
        return value
    keys = [key for key in LEAD if key in value]
    keys += [key for key in value if key not in LEAD]
    return {key: value[key] if key in UNTOUCHED else lead_first(value[key]) for key in keys}
