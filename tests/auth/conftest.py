from pathlib import Path

import pytest

from vendorgate.auth.devkeys import write_dev_keys


@pytest.fixture(scope="session")
def key_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("keys")
    write_dev_keys(directory)
    return directory
