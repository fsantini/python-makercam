from makercam.cam.grouping import group_paths
from tests._helpers import square


def test_groups_by_outer_boundary():
    paths = [square(0, 0, 10), square(2, 2, 3), square(20, 0, 4),
             square(21, 1, 1), square(3, 3, 1)]
    assert group_paths(paths, 0.001) == [[0, 1, 4], [2, 3]]


def test_disjoint_and_empty():
    assert group_paths([square(0, 0, 1), square(5, 0, 1)], 0.001) == [[0], [1]]
    assert group_paths([], 0.001) == []


def test_order_by_first_index():
    paths = [square(2, 2, 1), square(0, 0, 10)]
    g = group_paths(paths, 0.001)
    assert g == [[0, 1]]
