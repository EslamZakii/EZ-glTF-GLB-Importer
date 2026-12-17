"""Import options, persisted in Maya optionVars so drag & drop reuses the last settings."""
from dataclasses import asdict, dataclass, fields, replace

PREFIX = "ezGltfImporter_"
ANIMATION_MODES = ("none", "first", "all")


@dataclass(frozen=True)
class ImportOptions(object):
    scale: float = 100.0          # glTF metres -> Maya centimetres (real-world size)
    materials: bool = True
    skins: bool = True
    animation: str = "first"      # none | first | all (clips placed back to back)
    merge_vertices: bool = True
    set_timeline: bool = True

    def with_changes(self, **changes):
        return replace(self, **changes)

    def validated(self):
        scale = self.scale if self.scale > 0 else 100.0
        animation = self.animation if self.animation in ANIMATION_MODES else "first"
        return replace(self, scale=scale, animation=animation)

    @classmethod
    def load(cls):
        """Read saved options (falls back to defaults outside Maya or on bad values)."""
        try:
            from maya import cmds
        except ImportError:
            return cls()
        defaults = cls()
        values = {}
        for field in fields(cls):
            key = PREFIX + field.name
            if not cmds.optionVar(exists=key):
                continue
            raw = cmds.optionVar(q=key)
            kind = type(getattr(defaults, field.name))
            try:
                if kind is bool:
                    values[field.name] = bool(int(raw))
                elif kind is float:
                    values[field.name] = float(raw)
                else:
                    values[field.name] = str(raw)
            except (TypeError, ValueError):
                continue
        return cls(**values).validated()

    def save(self):
        from maya import cmds

        for name, value in asdict(self).items():
            key = PREFIX + name
            if isinstance(value, bool):
                cmds.optionVar(intValue=(key, int(value)))
            elif isinstance(value, float):
                cmds.optionVar(floatValue=(key, value))
            else:
                cmds.optionVar(stringValue=(key, str(value)))
