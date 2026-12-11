def test_package_exposes_version() -> None:
    import market_breadth

    assert market_breadth.__version__ == "0.1.0"
