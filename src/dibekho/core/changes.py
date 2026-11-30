"""What an edit changes on a note, shown before it is saved (user, 30/11/2026). Compares texts as the form shows them,
so it knows nothing of databases or windows. webapp/changes.js follows the same rules."""

from dataclasses import dataclass, field


@dataclass
class Item:
    """One line of a note. key: which product it is; name: how it is shown; fields: (what, its text), same order in
    the old and the new note. An empty text = nothing there."""
    key: object
    name: str
    fields: list = field(default_factory=list)


@dataclass
class Change:
    kind: str  # "head" | "changed" | "added" | "removed"
    name: str  # the product; "" for the head
    fields: list = field(default_factory=list)  # (what, old text, new text)


def compare(old_head, new_head, old_items: list[Item], new_items: list[Item]) -> list[Change]:
    """old_head, new_head: [(what, text), ...] in the same order. A product may stand on several lines: the lines that
    did not change are matched first, the others of the same product in their order."""
    out = []
    head = _fields(old_head, new_head)
    if head:
        out.append(Change("head", "", head))
    old_left = list(old_items)
    match: dict[int, Item] = {}
    for same in (True, False):
        for i, new in enumerate(new_items):
            if i in match:
                continue
            found = next((o for o in old_left if o.key == new.key and (not same or o.fields == new.fields)), None)
            if found is not None:
                match[i] = found
                old_left = [o for o in old_left if o is not found]
    for i, new in enumerate(new_items):
        if i not in match:
            out.append(Change("added", new.name, [(what, "", text) for what, text in new.fields if text]))
        else:
            diff = _fields(match[i].fields, new.fields)
            if diff:
                out.append(Change("changed", new.name, diff))
    out += [Change("removed", o.name, [(what, text, "") for what, text in o.fields if text]) for o in old_left]
    return out


def _fields(old, new) -> list:
    return [(what, a, b) for (what, a), (_, b) in zip(old, new) if a != b]
