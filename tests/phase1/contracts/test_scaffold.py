from warehouse_vpc import contracts


def test_contract_boundary_is_importable() -> None:
    assert contracts.__name__ == "warehouse_vpc.contracts"
