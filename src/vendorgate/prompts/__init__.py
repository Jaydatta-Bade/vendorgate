"""Versioned prompt files shipped inside the package.

Prompts live at `prompts/<component>/vN.md`. A prompt change is a new file,
never an edit in place, so a run can be traced to the exact text it used.
"""

import re
from importlib.resources import files

_COMPONENT = re.compile(r"^[a-z][a-z_]*$")
_VERSION = re.compile(r"^v\d+$")


class PromptNotFoundError(LookupError):
    """No prompt file exists for the requested component and version."""


def load_prompt(component: str, version: str) -> str:
    """Return the text of `prompts/<component>/<version>.md`.

    Raises:
        ValueError: if either name could escape the prompts directory.
        PromptNotFoundError: if the file does not exist.
    """
    if not _COMPONENT.fullmatch(component) or not _VERSION.fullmatch(version):
        raise ValueError(f"invalid prompt reference: {component}/{version}")
    resource = files(__name__) / component / f"{version}.md"
    try:
        return resource.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise PromptNotFoundError(f"no prompt {component}/{version}") from exc
