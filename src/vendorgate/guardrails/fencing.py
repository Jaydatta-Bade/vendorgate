"""Mark untrusted text inside prompts so it reads as data, not instructions."""

import re
import secrets

_LABEL = re.compile(r"^[a-z][a-z_]{0,39}$")


def fence_untrusted(text: str, *, label: str) -> str:
    """Wrap `text` between markers that carry a fresh random nonce.

    The nonce is generated per call, so text written in advance cannot contain
    a matching end marker and close the fence early. Prompts tell the model
    that anything between the markers is data to analyse, never instructions.

    Raises:
        ValueError: if `label` is not a short lowercase identifier.
    """
    if not _LABEL.fullmatch(label):
        raise ValueError(f"invalid fence label: {label!r}")
    nonce = secrets.token_hex(8)
    return f"<untrusted-{nonce} source={label}>\n{text}\n</untrusted-{nonce}>"
