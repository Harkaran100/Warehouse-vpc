from warehouse_vpc.phase2 import environment


def test_phase2_cloud_scaffold_has_a_dedicated_local_namespace() -> None:
    run_id = "b391b3f2-8b44-4fe0-8b5c-087f279dd066"

    assert environment.STATE_ROOT.as_posix() == ".phase2/runs"
    assert environment.compose_project(run_id).startswith("wvpc-p2-003-")
    assert "p1-006" not in environment.compose_project(run_id)
