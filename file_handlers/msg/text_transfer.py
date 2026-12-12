"""Compare and transfer localized text without a viewer or a chat session."""
import re
from uuid import UUID

from .msg_handler import MsgHandler


def read_msg(raw):
    if not MsgHandler.can_handle(raw):
        raise ValueError("Expected a GMSG file")
    doc = MsgHandler()
    doc.read(raw)
    return doc


def _language(value):
    return re.sub(r"[\s_-]+", "", str(value).strip().casefold())


def language_codes(doc, names):
    if len(set(doc.useLanguages)) != len(doc.useLanguages):
        raise ValueError("Duplicate language IDs in MSG")
    if not names:
        return list(doc.useLanguages)
    result = []
    for name in names:
        matches = [code for code in doc.useLanguages if str(name).strip() == str(code) or
                   _language(name) == _language(doc.get_language_name(code))]
        if len(matches) != 1:
            raise ValueError(f"Unknown or ambiguous language {name!r}")
        if matches[0] not in result:
            result.append(matches[0])
    return result


def _entries(doc, key):
    rows = {}
    for entry in doc.entries:
        value = str(UUID(entry["uuid"])) if key == "uuid" else entry["name"]
        if not value or value in rows:
            raise ValueError(f"Missing or duplicate {key} {value!r}. Choose another matching key.")
        rows[value] = entry
    return rows


def compare_text(target, donor, *, key="uuid", languages=None, entries=None):
    if key not in ("uuid", "name"):
        raise ValueError("Match entries by uuid or name")
    dst, src = _entries(target, key), _entries(donor, key)
    codes = language_codes(target, languages)
    available = language_codes(donor, None)
    if languages and not set(codes).issubset(available):
        raise ValueError("Selected language missing from the donor")
    codes = [code for code in codes if code in available]
    if not codes:
        raise ValueError("The files have no selected language in common")
    keys = set(dst) | set(src)
    if entries:
        keys = {str(UUID(item)) if key == "uuid" else item for item in entries}
        absent = keys - (dst.keys() & src.keys())
        if absent:
            raise ValueError(f"Selected entries must exist in both files: {sorted(absent)}")
    changes = []
    columns = [(code, target.useLanguages.index(code), available.index(code)) for code in codes]
    for ident in sorted(keys & dst.keys() & src.keys()):
        for code, i, j in columns:
            before, after = dst[ident]["content"][i], src[ident]["content"][j]
            if before != after:
                changes.append(dict(entry=ident, language=code, before=before, after=after))
    return dict(key=key, languages=codes, target_only=sorted(keys - src.keys()),
                donor_only=sorted(keys - dst.keys()), changes=changes)


def copy_text(raw, donor, **options):
    target = read_msg(raw)
    report = compare_text(target, donor, **options)
    if not report["changes"]:
        return raw, report
    rows = _entries(target, report["key"])
    for change in report["changes"]:
        index = target.useLanguages.index(change["language"])
        rows[change["entry"]]["content"][index] = change["after"]
    expected = target.to_json_dict()
    output = bytes(target.rebuild())
    reopened = read_msg(output)
    if reopened.to_json_dict() != expected or reopened.rebuild() != output:
        raise ValueError("MSG content or metadata changed during serialization")
    return output, report
