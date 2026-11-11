"""File access shared by the pack loaders."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

# Repository `data/` directory. Container images copy it to the same relative
# location (Phase 5), so the default holds in both places.
DEFAULT_DATA_DIR = Path(__file__).resolve().parents[3] / "data"


class PackLoadError(ValueError):
    """A pack file is missing, malformed or fails schema validation."""


def load_yaml_model[M: BaseModel](path: Path, model: type[M]) -> M:
    """Parse a YAML mapping from `path` and validate it as `model`.

    Only `yaml.safe_load` is used, so files cannot construct arbitrary Python
    objects.

    Raises:
        PackLoadError: naming the file, if it is unreadable or invalid.
    """
    try:
        raw = yaml.safe_load(read_text(path))
    except yaml.YAMLError as exc:
        raise PackLoadError(f"{path}: invalid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise PackLoadError(f"{path}: expected a YAML mapping, got {type(raw).__name__}")
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        raise PackLoadError(f"{path}: {exc}") from exc


def read_text(path: Path) -> str:
    """Read a UTF-8 pack file, raising `PackLoadError` if it does not exist."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise PackLoadError(f"{path}: file not found") from exc
