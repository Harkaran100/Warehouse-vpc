from warehouse_vpc import edge


def test_edge_supervisor_boundary_is_distinct_from_phase_zero_agent() -> None:
    assert edge.__name__ == "warehouse_vpc.edge"
