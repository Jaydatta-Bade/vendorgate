import vendorgate


def test_package_exposes_version() -> None:
    assert vendorgate.__version__
