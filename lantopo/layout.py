from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from math import atan2, ceil, cos, pi, sin, sqrt
from statistics import median

from lantopo.models import Link, Node, Topology


DEFAULT_NODE_WIDTH = 170.0
DEFAULT_NODE_HEIGHT = 132.0
HORIZONTAL_GAP = 150.0
VERTICAL_GAP = 190.0
COMPONENT_GAP = 320.0
CANVAS_MARGIN = 180.0


@dataclass
class _ComponentLayout:
    positions: dict[str, tuple[float, float]]
    width: float
    height: float
    edge_count: int


def auto_layout(topology: Topology) -> None:
    if not topology.nodes:
        return

    nodes_by_id = {node.id: node for node in topology.nodes}
    graph = _build_graph(topology, nodes_by_id)
    label_spans = _edge_label_spans(topology, nodes_by_id)
    components = _connected_components(graph, nodes_by_id)
    layouts = [
        _layout_component(component, graph, nodes_by_id, label_spans)
        for component in components
    ]
    positions = _pack_components(layouts)
    for node_id, (x, y) in positions.items():
        node = nodes_by_id[node_id]
        node.x = round(x, 1)
        node.y = round(y, 1)


def _build_graph(topology: Topology, nodes_by_id: dict[str, Node]) -> dict[str, set[str]]:
    graph = {node_id: set() for node_id in nodes_by_id}
    for link in topology.links:
        if link.source == link.target:
            continue
        if link.source not in nodes_by_id or link.target not in nodes_by_id:
            continue
        graph[link.source].add(link.target)
        graph[link.target].add(link.source)
    return graph


def _connected_components(
    graph: dict[str, set[str]],
    nodes_by_id: dict[str, Node],
) -> list[list[str]]:
    visited: set[str] = set()
    components: list[list[str]] = []
    for start in sorted(graph, key=lambda node_id: _node_sort_key(nodes_by_id[node_id])):
        if start in visited:
            continue
        queue = deque([start])
        visited.add(start)
        component: list[str] = []
        while queue:
            current = queue.popleft()
            component.append(current)
            for neighbor in sorted(graph[current], key=lambda node_id: _node_sort_key(nodes_by_id[node_id])):
                if neighbor in visited:
                    continue
                visited.add(neighbor)
                queue.append(neighbor)
        components.append(component)
    return sorted(
        components,
        key=lambda component: (
            -len(component),
            _node_sort_key(nodes_by_id[min(component, key=lambda node_id: _node_sort_key(nodes_by_id[node_id]))]),
        ),
    )


def _layout_component(
    component: list[str],
    graph: dict[str, set[str]],
    nodes_by_id: dict[str, Node],
    label_spans: dict[frozenset[str], float],
) -> _ComponentLayout:
    edge_count = sum(len(graph[node_id]) for node_id in component) // 2
    if len(component) == 1:
        node = nodes_by_id[component[0]]
        return _ComponentLayout(
            positions={node.id: (_node_width(node) / 2, _node_height(node) / 2)},
            width=_node_width(node),
            height=_node_height(node),
            edge_count=0,
        )

    hub_center = _hub_center(component, graph)
    if hub_center is not None and len(component) >= 6:
        return _layout_hub(component, hub_center, graph, nodes_by_id, label_spans, edge_count)
    return _layout_layered(component, graph, nodes_by_id, label_spans, edge_count)


def _hub_center(component: list[str], graph: dict[str, set[str]]) -> str | None:
    center = max(component, key=lambda node_id: len(graph[node_id]))
    minimum_degree = max(5, ceil((len(component) - 1) * 0.6))
    if len(graph[center]) >= minimum_degree:
        return center
    return None


def _layout_hub(
    component: list[str],
    center_id: str,
    graph: dict[str, set[str]],
    nodes_by_id: dict[str, Node],
    label_spans: dict[frozenset[str], float],
    edge_count: int,
) -> _ComponentLayout:
    center = nodes_by_id[center_id]
    first_level = sorted(
        graph[center_id],
        key=lambda node_id: _hub_angle_key(nodes_by_id[node_id], center),
    )
    required_arc = sum(
        sqrt(
            _node_width(nodes_by_id[node_id]) ** 2
            + _node_height(nodes_by_id[node_id]) ** 2
        )
        + HORIZONTAL_GAP * 0.65
        for node_id in first_level
    )
    center_radius = _node_radius(center)
    label_radius = max(
        (
            center_radius
            + _node_radius(nodes_by_id[node_id])
            + label_spans.get(frozenset((center_id, node_id)), 0.0)
            + 36.0
        )
        for node_id in first_level
    )
    radius = max(420.0, required_arc * 1.12 / (2 * pi), label_radius)
    positions = {center_id: (0.0, 0.0)}
    branch_angles: dict[str, float] = {}
    for index, node_id in enumerate(first_level):
        angle = -pi / 2 + (2 * pi * index / len(first_level))
        branch_angles[node_id] = angle
        positions[node_id] = (cos(angle) * radius, sin(angle) * radius)

    branch_for: dict[str, str] = {node_id: node_id for node_id in first_level}
    levels = {center_id: 0, **{node_id: 1 for node_id in first_level}}
    queue = deque(first_level)
    while queue:
        current = queue.popleft()
        for neighbor in sorted(graph[current], key=lambda node_id: _node_sort_key(nodes_by_id[node_id])):
            if neighbor in levels:
                continue
            branch_for[neighbor] = branch_for[current]
            levels[neighbor] = levels[current] + 1
            queue.append(neighbor)

    max_span = max(
        max(_node_width(nodes_by_id[node_id]), _node_height(nodes_by_id[node_id]))
        for node_id in component
    )
    radius_step = max_span + VERTICAL_GAP
    sector_width = 2 * pi / len(first_level)
    by_branch_level: dict[tuple[str, int], list[str]] = defaultdict(list)
    for node_id in component:
        if levels.get(node_id, 0) >= 2:
            by_branch_level[(branch_for[node_id], levels[node_id])].append(node_id)
    for (branch, level), node_ids in sorted(by_branch_level.items(), key=lambda item: (item[0][1], item[0][0])):
        node_ids.sort(key=lambda node_id: _node_sort_key(nodes_by_id[node_id]))
        span = min(sector_width * 0.72, max(0.18, (len(node_ids) - 1) * 0.16))
        for index, node_id in enumerate(node_ids):
            offset = 0.0 if len(node_ids) == 1 else -span / 2 + span * index / (len(node_ids) - 1)
            angle = branch_angles[branch] + offset
            node_radius = radius + (level - 1) * radius_step
            positions[node_id] = (cos(angle) * node_radius, sin(angle) * node_radius)
    normalized, width, height = _normalize_positions(positions, nodes_by_id)
    return _ComponentLayout(normalized, width, height, edge_count)


def _layout_layered(
    component: list[str],
    graph: dict[str, set[str]],
    nodes_by_id: dict[str, Node],
    label_spans: dict[frozenset[str], float],
    edge_count: int,
) -> _ComponentLayout:
    root = _choose_root(component, graph, nodes_by_id)
    levels = _breadth_levels(root, graph)
    layers: list[list[str]] = []
    max_level = max(levels.values(), default=0)
    for level in range(max_level + 1):
        node_ids = [node_id for node_id in component if levels[node_id] == level]
        node_ids.sort(key=lambda node_id: _stable_position_key(nodes_by_id[node_id]))
        layers.append(node_ids)

    _reduce_crossings(layers, levels, graph, nodes_by_id)
    positions = _assign_layer_positions(layers, levels, graph, nodes_by_id, label_spans)
    normalized, width, height = _normalize_positions(positions, nodes_by_id)
    return _ComponentLayout(normalized, width, height, edge_count)


def _choose_root(
    component: list[str],
    graph: dict[str, set[str]],
    nodes_by_id: dict[str, Node],
) -> str:
    role_weight = {
        "core": 60,
        "router": 55,
        "firewall": 52,
        "distribution": 45,
        "access": 25,
        "server": 10,
        "other": 0,
        "endpoint": -20,
    }

    def score(node_id: str) -> tuple[float, float, float, str]:
        node = nodes_by_id[node_id]
        role_score = role_weight.get(node.role.lower(), 0)
        degree_score = len(graph[node_id]) * 12
        manual_top_bias = -float(node.y) * 0.001
        return role_score + degree_score, manual_top_bias, -float(node.x), node.name.lower()

    return max(component, key=score)


def _breadth_levels(root: str, graph: dict[str, set[str]]) -> dict[str, int]:
    levels = {root: 0}
    queue = deque([root])
    while queue:
        current = queue.popleft()
        for neighbor in sorted(graph[current]):
            if neighbor in levels:
                continue
            levels[neighbor] = levels[current] + 1
            queue.append(neighbor)
    return levels


def _reduce_crossings(
    layers: list[list[str]],
    levels: dict[str, int],
    graph: dict[str, set[str]],
    nodes_by_id: dict[str, Node],
) -> None:
    if len(layers) < 2:
        return
    best_layers = [list(layer) for layer in layers]
    best_crossings = _count_crossings(best_layers, levels, graph)
    node_count = sum(len(layer) for layer in layers)
    iteration_count = 6 if node_count >= 140 else 10
    transpose_passes = 1 if node_count >= 140 else 4
    for _iteration in range(iteration_count):
        for level in range(1, len(layers)):
            _sort_layer_by_neighbors(layers, level, level - 1, graph, nodes_by_id)
        for level in range(len(layers) - 2, -1, -1):
            _sort_layer_by_neighbors(layers, level, level + 1, graph, nodes_by_id)
        _transpose_layers(layers, levels, graph, transpose_passes)
        crossings = _count_crossings(layers, levels, graph)
        if crossings < best_crossings:
            best_crossings = crossings
            best_layers = [list(layer) for layer in layers]
        if best_crossings == 0:
            break
    layers[:] = best_layers


def _sort_layer_by_neighbors(
    layers: list[list[str]],
    level: int,
    reference_level: int,
    graph: dict[str, set[str]],
    nodes_by_id: dict[str, Node],
) -> None:
    reference_order = {node_id: index for index, node_id in enumerate(layers[reference_level])}
    current_order = {node_id: index for index, node_id in enumerate(layers[level])}

    def key(node_id: str) -> tuple[float, int, tuple[float, float, str]]:
        neighbor_positions = sorted(
            reference_order[neighbor]
            for neighbor in graph[node_id]
            if neighbor in reference_order
        )
        barycenter = sum(neighbor_positions) / len(neighbor_positions) if neighbor_positions else float("inf")
        return barycenter, current_order[node_id], _stable_position_key(nodes_by_id[node_id])

    layers[level].sort(key=key)


def _transpose_layers(
    layers: list[list[str]],
    levels: dict[str, int],
    graph: dict[str, set[str]],
    max_passes: int,
) -> None:
    current_crossings = _count_crossings(layers, levels, graph)
    for _pass in range(max_passes):
        improved = False
        for layer in layers:
            for index in range(len(layer) - 1):
                layer[index], layer[index + 1] = layer[index + 1], layer[index]
                crossings = _count_crossings(layers, levels, graph)
                if crossings < current_crossings:
                    current_crossings = crossings
                    improved = True
                else:
                    layer[index], layer[index + 1] = layer[index + 1], layer[index]
        if not improved:
            return


def _count_crossings(
    layers: list[list[str]],
    levels: dict[str, int],
    graph: dict[str, set[str]],
) -> int:
    crossings = 0
    orders = [{node_id: index for index, node_id in enumerate(layer)} for layer in layers]
    for level in range(len(layers) - 1):
        targets_by_source: dict[int, list[int]] = defaultdict(list)
        for source in layers[level]:
            for target in graph[source]:
                if levels.get(target) == level + 1:
                    targets_by_source[orders[level][source]].append(orders[level + 1][target])
        crossings += _inversion_crossings(targets_by_source, len(layers[level + 1]))
    return crossings


def _inversion_crossings(targets_by_source: dict[int, list[int]], target_count: int) -> int:
    if target_count < 2:
        return 0
    tree = [0] * (target_count + 1)
    seen = 0
    crossings = 0

    def prefix_sum(index: int) -> int:
        total = 0
        while index > 0:
            total += tree[index]
            index -= index & -index
        return total

    def add(index: int) -> None:
        while index < len(tree):
            tree[index] += 1
            index += index & -index

    for source_index in sorted(targets_by_source):
        targets = targets_by_source[source_index]
        for target_index in targets:
            one_based = target_index + 1
            crossings += seen - prefix_sum(one_based)
        for target_index in targets:
            add(target_index + 1)
            seen += 1
    return crossings


def _assign_layer_positions(
    layers: list[list[str]],
    levels: dict[str, int],
    graph: dict[str, set[str]],
    nodes_by_id: dict[str, Node],
    label_spans: dict[frozenset[str], float],
) -> dict[str, tuple[float, float]]:
    positions: dict[str, tuple[float, float]] = {}
    y_cursor = 0.0
    for layer in layers:
        max_height = max((_node_height(nodes_by_id[node_id]) for node_id in layer), default=DEFAULT_NODE_HEIGHT)
        center_y = y_cursor + max_height / 2
        centers = _packed_centers(layer, nodes_by_id)
        for node_id, center_x in zip(layer, centers):
            positions[node_id] = (center_x, center_y)
        level = levels[layer[0]] if layer else 0
        link_clearance = _layer_label_clearance(level, levels, graph, label_spans)
        y_cursor += max_height + max(VERTICAL_GAP, link_clearance)

    for _iteration in range(5):
        for level in range(1, len(layers)):
            _align_layer(layers[level], level - 1, positions, levels, graph, nodes_by_id)
        for level in range(len(layers) - 2, -1, -1):
            _align_layer(layers[level], level + 1, positions, levels, graph, nodes_by_id)
    return positions


def _packed_centers(layer: list[str], nodes_by_id: dict[str, Node]) -> list[float]:
    if not layer:
        return []
    centers = [0.0]
    for previous, current in zip(layer, layer[1:]):
        distance = (_node_width(nodes_by_id[previous]) + _node_width(nodes_by_id[current])) / 2 + HORIZONTAL_GAP
        centers.append(centers[-1] + distance)
    midpoint = (centers[0] + centers[-1]) / 2
    return [center - midpoint for center in centers]


def _align_layer(
    layer: list[str],
    adjacent_level: int,
    positions: dict[str, tuple[float, float]],
    levels: dict[str, int],
    graph: dict[str, set[str]],
    nodes_by_id: dict[str, Node],
) -> None:
    if not layer:
        return
    desired_offsets: list[float] = []
    for node_id in layer:
        adjacent = [
            positions[neighbor][0]
            for neighbor in graph[node_id]
            if levels.get(neighbor) == adjacent_level and neighbor in positions
        ]
        if adjacent:
            desired_offsets.append(sum(adjacent) / len(adjacent) - positions[node_id][0])
    if not desired_offsets:
        return
    shift = median(desired_offsets)
    shifted = {node_id: positions[node_id][0] + shift for node_id in layer}
    compacted: dict[str, float] = {}
    for index, node_id in enumerate(layer):
        x = shifted[node_id]
        if index:
            previous = layer[index - 1]
            minimum = compacted[previous] + (
                _node_width(nodes_by_id[previous]) + _node_width(nodes_by_id[node_id])
            ) / 2 + HORIZONTAL_GAP
            x = max(x, minimum)
        compacted[node_id] = x
    correction = median(shifted[node_id] - compacted[node_id] for node_id in layer)
    for node_id in layer:
        _old_x, y = positions[node_id]
        positions[node_id] = (compacted[node_id] + correction, y)


def _normalize_positions(
    positions: dict[str, tuple[float, float]],
    nodes_by_id: dict[str, Node],
) -> tuple[dict[str, tuple[float, float]], float, float]:
    left = min(x - _node_width(nodes_by_id[node_id]) / 2 for node_id, (x, _y) in positions.items())
    right = max(x + _node_width(nodes_by_id[node_id]) / 2 for node_id, (x, _y) in positions.items())
    top = min(y - _node_height(nodes_by_id[node_id]) / 2 for node_id, (_x, y) in positions.items())
    bottom = max(y + _node_height(nodes_by_id[node_id]) / 2 for node_id, (_x, y) in positions.items())
    normalized = {
        node_id: (x - left, y - top)
        for node_id, (x, y) in positions.items()
    }
    return normalized, right - left, bottom - top


def _pack_components(layouts: list[_ComponentLayout]) -> dict[str, tuple[float, float]]:
    if not layouts:
        return {}
    ordered = sorted(
        layouts,
        key=lambda layout: (-(len(layout.positions) + layout.edge_count), -layout.width * layout.height),
    )
    total_area = sum((layout.width + COMPONENT_GAP) * (layout.height + COMPONENT_GAP) for layout in ordered)
    target_width = max(
        max(layout.width for layout in ordered),
        min(5600.0, max(1800.0, sqrt(total_area) * 1.55)),
    )
    positions: dict[str, tuple[float, float]] = {}
    x_cursor = CANVAS_MARGIN
    y_cursor = CANVAS_MARGIN
    row_height = 0.0
    for layout in ordered:
        if x_cursor > CANVAS_MARGIN and x_cursor + layout.width > CANVAS_MARGIN + target_width:
            x_cursor = CANVAS_MARGIN
            y_cursor += row_height + COMPONENT_GAP
            row_height = 0.0
        for node_id, (x, y) in layout.positions.items():
            positions[node_id] = (x_cursor + x, y_cursor + y)
        x_cursor += layout.width + COMPONENT_GAP
        row_height = max(row_height, layout.height)
    return positions


def _node_width(node: Node) -> float:
    return _dimension(node.metadata.get("node_width"), DEFAULT_NODE_WIDTH)


def _node_height(node: Node) -> float:
    return _dimension(node.metadata.get("node_height"), DEFAULT_NODE_HEIGHT)


def _node_radius(node: Node) -> float:
    return sqrt((_node_width(node) / 2) ** 2 + (_node_height(node) / 2) ** 2)


def _edge_label_spans(
    topology: Topology,
    nodes_by_id: dict[str, Node],
) -> dict[frozenset[str], float]:
    spans: dict[frozenset[str], float] = {}
    for link in topology.links:
        if link.source not in nodes_by_id or link.target not in nodes_by_id:
            continue
        pair = frozenset((link.source, link.target))
        spans[pair] = max(spans.get(pair, 0.0), _link_label_span(link))
    return spans


def _link_label_span(link: Link) -> float:
    character_count = len(str(link.source_port).strip()) + len(str(link.target_port).strip())
    if not character_count:
        return 0.0
    return min(520.0, character_count * 7.2 + 28.0)


def _layer_label_clearance(
    level: int,
    levels: dict[str, int],
    graph: dict[str, set[str]],
    label_spans: dict[frozenset[str], float],
) -> float:
    spans = [
        label_spans.get(frozenset((source, target)), 0.0) + 32.0
        for source, neighbors in graph.items()
        if levels.get(source) == level
        for target in neighbors
        if levels.get(target) == level + 1
    ]
    return min(620.0, max(spans, default=VERTICAL_GAP))


def _dimension(value: object, default: float) -> float:
    try:
        return min(900.0, max(default, float(value)))
    except (TypeError, ValueError):
        return default


def _node_sort_key(node: Node) -> tuple[str, str]:
    return node.name.lower(), node.id


def _stable_position_key(node: Node) -> tuple[float, float, str]:
    return float(node.x), float(node.y), node.name.lower()


def _hub_angle_key(node: Node, center: Node) -> tuple[float, str, str]:
    dx = float(node.x) - float(center.x)
    dy = float(node.y) - float(center.y)
    if abs(dx) < 0.001 and abs(dy) < 0.001:
        angle = float("inf")
    else:
        angle = (atan2(dy, dx) + pi / 2) % (2 * pi)
    return angle, node.name.lower(), node.id
