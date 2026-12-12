"""Two-way copy or three-way transfer of selected scalar and material values."""
import math
from dataclasses import dataclass, field


def _check(value):
    if isinstance(value, dict):
        for part in value.values():
            _check(part)
    elif isinstance(value, (list, tuple)):
        for part in value:
            _check(part)
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError('Cannot transfer nonfinite values')


@dataclass
class TransferPlan:
    changes: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    kept: list = field(default_factory=list)
    unchanged: int = 0

    def compare(self, target, donor, *, base=None, **identity):
        """All callers exclude nullable fields. An omitted base means direct copy."""
        for value in (target, donor, base):
            _check(value)
        if target == donor:
            self.unchanged += 1
            return
        row = dict(identity, target=target, donor=donor)
        if base is not None:
            row['base'] = base
            if base == donor:
                self.kept.append(row)
                return
            if base != target:
                self.conflicts.append(row)
                return
        self.changes.append(row)

    def report(self):
        return dict(changes=self.changes, conflicts=self.conflicts, kept=self.kept,
                    unchanged=self.unchanged, applicable=not self.conflicts)

    def ensure_applicable(self):
        if self.conflicts:
            names = ', '.join(item['field'] for item in self.conflicts[:10])
            raise ValueError(f'{len(self.conflicts)} conflicting edits ({names}). Run compare to inspect values.')
