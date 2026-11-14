from pathlib import Path

import pytest

from vendorgate.auth.devkeys import write_dev_keys


def test_private_keys_are_owner_only_and_never_overwritten_silently(tmp_path: Path) -> None:
    written = write_dev_keys(tmp_path)

    private = [p for p in written if "private" in p.name]
    assert len(written) == 4
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in private)
    with pytest.raises(FileExistsError, match="keys already exist"):
        write_dev_keys(tmp_path)
    assert write_dev_keys(tmp_path, overwrite=True) == written
