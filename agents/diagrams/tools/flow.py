"""A diagram of boxes and arrows, laid out by the program: a flowchart, a process, an organisation, a system.

The person (or the model) says what the boxes are and what points at what. Where each box goes is worked out
here, in code, so nothing overlaps and the same input always gives the same picture:

1. **Loops are found** and, for the layout alone, turned round, so the rest can treat the diagram as flowing one
   way. A turned arrow is still drawn pointing the way it was given.
2. **Each box is given a rank:** as far from the start as its longest way in.
3. **An arrow that skips ranks** is given a stepping stone in each rank it passes, so it has a lane of its own
   and does not run through a box.
4. **Each rank is put in the order** that crosses the fewest arrows: boxes move toward the middle of what they
   are joined to, rank by rank, down and up, several times.
5. **Boxes are placed** above or beside what they are joined to, as nearly as their neighbours leave room.
"""

from __future__ import annotations

import math
from typing import Any

from .kit import THEMES, TINTS, NotDrawn, Svg, arrived, checked, headed, n, tidy, width, wrapped

NODES_MOST, EDGES_MOST = 60, 120
FONT, SMALL = 15, 12.5
PAD_X, PAD_Y, LEADING = 18, 13, 1.32
GAP, RANK_GAP, LANE = 34, 64, 22
MARGIN = 36
SHAPES = ("box", "round", "pill", "diamond", "circle", "note")


class Node:
    def __init__(self, ident: str, label: str = "", shape: str = "box", color: str = "", note: str = ""):
        self.id, self.label, self.shape, self.color, self.note = ident, label, shape, color, note
        self.real = True
        self.rank = 0
        self.spot = 0.0          # where its middle is, across the rank
        self.lines: list[str] = []
        self.notes: list[str] = []
        self.w = self.h = 0.0
        self.x = self.y = 0.0

    def measure(self) -> None:
        room = 190 if self.shape != "diamond" else 150
        self.lines = wrapped(self.label, FONT, room, most=5, bold=True)
        self.notes = wrapped(self.note, SMALL, room, most=3) if self.note else []
        text_w = max([width(line, FONT, True) for line in self.lines] + [width(line, SMALL) for line in self.notes])
        text_h = len(self.lines) * FONT * LEADING + (len(self.notes) * SMALL * LEADING + 5 if self.notes else 0)
        self.w, self.h = max(96.0, text_w + 2 * PAD_X), max(46.0, text_h + 2 * PAD_Y)
        if self.shape == "diamond":
            self.w, self.h = self.w * 1.42 + 8, self.h * 1.5 + 14
        elif self.shape == "circle":
            self.w = self.h = max(self.w, self.h) + 6
        elif self.shape == "pill":
            self.w += self.h * 0.35


def laid_out(nodes: list[Node], edges: list[dict[str, Any]], across: bool) -> tuple[list[dict[str, Any]], float, float]:
    """Every node given its place, and every edge the points it passes through: (the edges, the width, the
    height) of what was laid out, from 0, 0.

    Parts that nothing joins are laid out one by one and set side by side in rows, so twenty loose boxes make a
    block and not one line twenty boxes long."""
    group = {node.id: node.id for node in nodes}

    def top(ident: str) -> str:
        while group[ident] != ident:
            group[ident] = group[group[ident]]
            ident = group[ident]
        return ident

    for edge in edges:
        a, b = top(edge["from"]), top(edge["to"])
        if a != b:
            group[b] = a
    parts: dict[str, tuple[list[Node], list[dict[str, Any]]]] = {}
    for node in nodes:
        parts.setdefault(top(node.id), ([], []))[0].append(node)
    for edge in edges:
        parts[top(edge["from"])][1].append(edge)
    if len(parts) == 1:
        return part_laid_out(nodes, edges, across)
    done = [(part_nodes, *part_laid_out(part_nodes, part_edges, across)) for part_nodes, part_edges in parts.values()]
    apart = 44.0
    area = sum((wide + apart) * (tall + apart) for _, _, wide, tall in done)
    longest = max(max(wide for _, _, wide, _ in done), math.sqrt(area * (2.2 if across else 1.5)))
    routed: list[dict[str, Any]] = []
    x = y = row = most = 0.0
    for part_nodes, part_routed, wide, tall in done:
        if x > 0 and x + wide > longest + 0.5:
            x, y, row = 0.0, y + row + apart, 0.0
        for node in part_nodes:
            node.x, node.y = node.x + x, node.y + y
        for edge in part_routed:
            edge["points"] = [(px + x, py + y) for px, py in edge["points"]]
        routed.extend(part_routed)
        x, row, most = x + wide + apart, max(row, tall), max(most, x + wide)
    return routed, most, y + row


def part_laid_out(nodes: list[Node], edges: list[dict[str, Any]], across: bool) -> tuple[list[dict[str, Any]], float, float]:
    """One joined-up part of the diagram, laid out: (the edges, the width, the height), from 0, 0."""
    by_id = {node.id: node for node in nodes}
    order = {node.id: place for place, node in enumerate(nodes)}
    for node in nodes:
        node.measure()

    # 1. Loops: an arrow that leads back to a box still being walked from is turned round for the layout.
    forward: dict[str, list[str]] = {node.id: [] for node in nodes}
    for edge in edges:
        edge["turned"] = False
    state: dict[str, int] = {}
    out: dict[str, list[dict]] = {node.id: [] for node in nodes}
    for edge in edges:
        out[edge["from"]].append(edge)
    for start in nodes:
        if state.get(start.id):
            continue
        stack = [(start.id, iter(out[start.id]))]
        state[start.id] = 1
        while stack:
            here, following = stack[-1]
            for edge in following:
                there = edge["to"]
                if state.get(there) == 1:
                    edge["turned"] = True
                elif not state.get(there):
                    state[there] = 1
                    stack.append((there, iter(out[there])))
                    break
            else:
                state[here] = 2
                stack.pop()
    links = [((e["to"], e["from"]) if e["turned"] else (e["from"], e["to"])) for e in edges]
    for a, b in links:
        forward[a].append(b)

    # 2. Ranks: as far from a start as the longest way in.
    into = {node.id: 0 for node in nodes}
    for a, b in links:
        into[b] += 1
    ready = [node.id for node in nodes if into[node.id] == 0]
    rank = {node.id: 0 for node in nodes}
    while ready:
        here = ready.pop(0)
        for there in forward[here]:
            rank[there] = max(rank[there], rank[here] + 1)
            into[there] -= 1
            if into[there] == 0:
                ready.append(there)
    for node in nodes:
        node.rank = rank[node.id]

    # 3. Stepping stones for arrows that skip ranks.
    ranks: list[list[Node]] = [[] for _ in range(max(rank.values(), default=0) + 1)]
    for node in nodes:
        ranks[node.rank].append(node)
    above: dict[str, list[str]] = {}
    below: dict[str, list[str]] = {}
    chains: list[list[Node]] = []
    for number, (a, b) in enumerate(links):
        chain = [by_id[a]]
        for level in range(rank[a] + 1, rank[b]):
            stone = Node(f"\x00{number}:{level}")
            stone.real, stone.rank, stone.w, stone.h = False, level, LANE, 0.0
            order[stone.id] = order[a] + 0.5
            ranks[level].append(stone)
            chain.append(stone)
        chain.append(by_id[b])
        chains.append(chain)
        for one, two in zip(chain, chain[1:]):
            below.setdefault(one.id, []).append(two.id)
            above.setdefault(two.id, []).append(one.id)

    # 4. The order in each rank: toward the middle of what each is joined to.
    for level in ranks:
        level.sort(key=lambda node: order[node.id])
    place = {node.id: float(spot) for level in ranks for spot, node in enumerate(level)}

    def crossings() -> int:
        total = 0
        for upper in ranks[:-1]:
            pairs = sorted((place[a.id], place[b]) for a in upper for b in below.get(a.id, []))
            total += sum(1 for i, (_, y1) in enumerate(pairs) for (_, y2) in pairs[i + 1:] if y2 < y1)
        return total

    best, best_cross = dict(place), crossings()
    for sweep in range(24):
        going_down = sweep % 2 == 0
        for level in (ranks[1:] if going_down else reversed(ranks[:-1])):
            joined = above if going_down else below
            for node in level:
                near = [place[other] for other in joined.get(node.id, [])]
                node.spot = sum(near) / len(near) if near else place[node.id]
            level.sort(key=lambda node: (node.spot, order[node.id]))
            for spot, node in enumerate(level):
                place[node.id] = float(spot)
        found = crossings()
        if found < best_cross:
            best, best_cross = dict(place), found
        if best_cross == 0:
            break
    for level in ranks:
        level.sort(key=lambda node: best[node.id])

    # 5. Places. ``wide`` is a node's size across its rank, ``deep`` its size along the flow.
    def wide(node: Node) -> float:
        return node.h if across else node.w

    def deep(node: Node) -> float:
        return node.w if across else node.h

    def room(a: Node, b: Node) -> float:
        return (wide(a) + wide(b)) / 2 + (GAP if a.real and b.real else GAP * 0.6)

    nodes_by_id = {node.id: node for level in ranks for node in level}

    def placed(levels: list[list[Node]], joined: dict[str, list[str]]) -> dict[str, float]:
        """One placing of every node across its rank, after Brandes and Koepf: each node is lined up with the
        middle one of those it is joined to in the rank before, where that crosses nothing already lined up, and
        the lines so made are then set as close together as their sizes allow.

        What is lined up first decides what stays straight: the inside of a long arrow, then box under box, and
        only then an arrow's end under its box - so a long arrow bends where it leaves, not a box out of line."""
        spot = {node.id: place for level in levels for place, node in enumerate(level)}
        root = {ident: ident for ident in spot}
        nxt = {ident: ident for ident in spot}
        for upper, level in zip(levels, levels[1:]):
            taken: list[tuple[int, int]] = []
            done: set[str] = set()
            for stage in range(3):
                for node in level:
                    if node.id in done:
                        continue
                    ups = sorted(joined.get(node.id, []), key=spot.__getitem__)
                    if stage == 0:
                        ups = [] if node.real else [u for u in ups if not nodes_by_id[u].real]
                    elif stage == 1:
                        ups = [u for u in ups if nodes_by_id[u].real] if node.real else []
                    if not ups:
                        continue
                    for middle in sorted({(len(ups) - 1) // 2, len(ups) // 2}):
                        other = ups[middle]
                        if node.id not in done and all(
                                (spot[other] - a) * (spot[node.id] - b) > 0 for a, b in taken):
                            nxt[other], root[node.id] = node.id, root[other]
                            nxt[node.id] = root[node.id]
                            taken.append((spot[other], spot[node.id]))
                            done.add(node.id)
        # The lines, left to right: each as far left as those before it allow, then moved right against the
        # next one where that leaves no gap for nothing.
        after: dict[str, dict[str, float]] = {ident: {} for ident in spot if root[ident] == ident}
        waits = {ident: 0 for ident in after}
        for level in levels:
            for one, two in zip(level, level[1:]):
                a, b = root[one.id], root[two.id]
                if b not in after[a]:
                    waits[b] += 1
                after[a][b] = max(after[a].get(b, 0.0), room(one, two))
        ready = [ident for ident in after if waits[ident] == 0]
        ordered, at = [], {ident: 0.0 for ident in after}
        while ready:
            here = ready.pop()
            ordered.append(here)
            for there, apart in after[here].items():
                at[there] = max(at[there], at[here] + apart)
                waits[there] -= 1
                if waits[there] == 0:
                    ready.append(there)
        for here in reversed(ordered):
            if after[here]:
                at[here] = max(at[here], min(at[there] - apart for there, apart in after[here].items()))
        return {ident: at[root[ident]] for ident in spot}

    flipped = [list(reversed(level)) for level in ranks]
    four = [
        placed(ranks, above),
        {ident: -value for ident, value in placed(flipped, above).items()},
        placed(list(reversed(ranks)), below),
        {ident: -value for ident, value in placed(list(reversed(flipped)), below).items()},
    ]

    def edges_of(found: dict[str, float]) -> tuple[float, float]:
        return (min(found[i] - wide(nodes_by_id[i]) / 2 for i in found),
                max(found[i] + wide(nodes_by_id[i]) / 2 for i in found))

    spans = [edges_of(found) for found in four]
    narrowest = min(range(4), key=lambda which: spans[which][1] - spans[which][0])
    for which, found in enumerate(four):
        # Those packed from the left share a left edge with the narrowest, those from the right its right edge.
        move = (spans[narrowest][0] - spans[which][0]) if which % 2 == 0 else (spans[narrowest][1] - spans[which][1])
        for ident in found:
            found[ident] += move
    for ident, node in nodes_by_id.items():
        values = sorted(found[ident] for found in four)
        node.spot = (values[1] + values[2]) / 2
    for level in ranks:
        for one, two in zip(level, level[1:]):
            two.spot = max(two.spot, one.spot + room(one, two))
    # Taking the middle of four placings can leave a box a hair off the one it hangs from: where there is room,
    # it is moved that hair, so the arrow between them is straight and not almost straight.
    for level in ranks[1:]:
        for place_, node in enumerate(level):
            near = [nodes_by_id[other].spot for other in above.get(node.id, [])]
            near = [value for value in near if 0 < abs(value - node.spot) < 9]
            if not near:
                continue
            wanted = min(near, key=lambda value: abs(value - node.spot))
            left = level[place_ - 1].spot + room(level[place_ - 1], node) if place_ else -math.inf
            right = level[place_ + 1].spot - room(node, level[place_ + 1]) if place_ + 1 < len(level) else math.inf
            if left <= wanted <= right:
                node.spot = wanted
    labelled = any(edge.get("label") for edge in edges)
    # Room between ranks: enough for a label to sit on its arrow with line showing either side of it.
    widest = max((width(edge["label"], SMALL) for edge in edges if edge.get("label")), default=0.0)
    between = max(RANK_GAP + 10, widest + 14 + 44) if across else RANK_GAP + (26 if labelled else 0)
    along = 0.0
    depth_of: list[tuple[float, float]] = []
    for level in ranks:
        depth = max((deep(node) for node in level), default=0.0)
        depth_of.append((along, depth))
        along += depth + between
    least = min((node.spot - wide(node) / 2 for level in ranks for node in level), default=0.0)
    most = max((node.spot + wide(node) / 2 for level in ranks for node in level), default=0.0)
    for level, (start, depth) in zip(ranks, depth_of):
        for node in level:
            middle, cross = start + depth / 2, node.spot - least
            node.x, node.y = (middle, cross) if across else (cross, middle)

    # Where each arrow leaves and arrives: several on one side of a box are spread along that side, in the order
    # of where they go, so they neither share a point nor cross on the way out.
    def cross(node: Node) -> float:
        return node.y if across else node.x

    leaving: dict[str, list[tuple[float, int]]] = {}
    arriving: dict[str, list[tuple[float, int]]] = {}
    for number, chain in enumerate(chains):
        leaving.setdefault(chain[0].id, []).append((cross(chain[1]), number))
        arriving.setdefault(chain[-1].id, []).append((cross(chain[-2]), number))
    port: dict[tuple[int, str], float] = {}
    for side, held in (("out", leaving), ("in", arriving)):
        for ident, ends in held.items():
            node = nodes_by_id[ident]
            if len(ends) < 2:
                continue
            ends.sort()
            share = 0.4 if node.shape in ("diamond", "circle") or (node.shape == "pill" and across) else 0.62
            spread = min(wide(node) * share, 24.0 * (len(ends) - 1))
            moves = [-spread / 2 + spread * place_ / (len(ends) - 1) for place_ in range(len(ends))]
            # An arrow to a box straight ahead leaves from the middle and stays straight; the rest keep their
            # distance from it, as far as the side is long.
            ahead = [place_ for place_, (where, _) in enumerate(ends) if abs(where - cross(node)) < 0.5]
            if ahead:
                straight = min(ahead, key=lambda place_: abs(moves[place_]))
                limit = wide(node) * share / 2
                moves = [max(-limit, min(limit, move - moves[straight])) for move in moves]
            for move, (_, number) in zip(moves, ends):
                port[(number, side)] = move

    def reach(node: Node, move: float) -> float:
        """How far from its middle, along the flow, a node's outline is at ``move`` across from its middle."""
        half_deep, half_wide = deep(node) / 2, wide(node) / 2
        off = min(abs(move), half_wide)
        if node.shape == "diamond":
            return half_deep * (1 - off / half_wide)
        if node.shape == "circle":
            return math.sqrt(max(half_wide ** 2 - off ** 2, 0.0))
        if node.shape == "pill":
            radius = min(node.w, node.h) / 2
            if across:
                return half_deep - radius + math.sqrt(max(radius ** 2 - off ** 2, 0.0))
            if off > half_wide - radius:
                return math.sqrt(max(radius ** 2 - (off - (half_wide - radius)) ** 2, 0.0))
        return half_deep

    # The points each arrow passes through, from the side of one box to the side of the next.
    routed = []
    for number, (edge, chain) in enumerate(zip(edges, chains)):
        points = []
        for spot, node in enumerate(chain):
            if not node.real:
                points.append((node.x, node.y))
                continue
            move = port.get((number, "out" if spot == 0 else "in"), 0.0)
            along_ = reach(node, move) if spot == 0 else -reach(node, move)
            points.append((node.x + along_, node.y + move) if across else (node.x + move, node.y + along_))
        routed.append({**edge, "points": points})
    total_along = along - between
    return routed, (total_along if across else most - least), (most - least if across else total_along)


def curve(points: list[tuple[float, float]], across: bool) -> str:
    """A smooth line through the points, leaving and arriving along the flow."""
    d = f"M{n(points[0][0])},{n(points[0][1])}"
    for a, b in zip(points, points[1:]):
        if across:
            bend = (b[0] - a[0]) / 2
            d += f" C{n(a[0] + bend)},{n(a[1])} {n(b[0] - bend)},{n(b[1])} {n(b[0])},{n(b[1])}"
        else:
            bend = (b[1] - a[1]) / 2
            d += f" C{n(a[0])},{n(a[1] + bend)} {n(b[0])},{n(b[1] - bend)} {n(b[0])},{n(b[1])}"
    return d


def on_curve(a: tuple[float, float], b: tuple[float, float], share: float, across: bool) -> tuple[float, float]:
    """The point a share of the way along the curve between two points, as ``curve`` draws it."""
    if across:
        bend = (b[0] - a[0]) / 2
        one, two = (a[0] + bend, a[1]), (b[0] - bend, b[1])
    else:
        bend = (b[1] - a[1]) / 2
        one, two = (a[0], a[1] + bend), (b[0], b[1] - bend)
    s = 1 - share
    return (s ** 3 * a[0] + 3 * s * s * share * one[0] + 3 * s * share * share * two[0] + share ** 3 * b[0],
            s ** 3 * a[1] + 3 * s * s * share * one[1] + 3 * s * share * share * two[1] + share ** 3 * b[1])


def head(tip: tuple[float, float], across: bool, back: bool, size: float = 9.0) -> list[tuple[float, float]]:
    """An arrow's point at ``tip``: along the flow, or against it for an arrow drawn backwards."""
    way = -1 if back else 1
    if across:
        return [tip, (tip[0] - way * size * 1.25, tip[1] - size * 0.62), (tip[0] - way * size * 1.25, tip[1] + size * 0.62)]
    return [tip, (tip[0] - size * 0.62, tip[1] - way * size * 1.25), (tip[0] + size * 0.62, tip[1] - way * size * 1.25)]


def drawn(given: dict[str, Any], progress: float = 1.0) -> tuple[str, float, float, dict[str, int]]:
    """The diagram as SVG, its size, and what it holds. ``progress`` under 1 is a frame of its animation: the
    ranks come in one after another, each with the arrows that reach it, on the finished diagram's layout."""
    theme_name = str(given.get("theme") or "light")
    theme = THEMES[theme_name]
    across = str(given.get("direction") or "down") == "right"
    title, subtitle = tidy(given.get("title"), 120), tidy(given.get("subtitle"), 200)
    seen: dict[str, Node] = {}
    for raw in given.get("nodes") or []:
        ident = tidy(raw.get("id"), 60)
        if not ident:
            raise NotDrawn("Every node needs an id.")
        if ident in seen:
            raise NotDrawn(f"Two nodes have the id '{ident}': each id names one node.")
        label = tidy(raw.get("label"), 160) or ident
        note = tidy(raw.get("note"), 160)
        checked(label, note)
        seen[ident] = Node(ident, label, str(raw.get("shape") or "box"), str(raw.get("color") or ""), note)
    if not seen:
        raise NotDrawn("There is no node to draw.")
    if len(seen) > NODES_MOST:
        raise NotDrawn(f"A diagram holds {NODES_MOST} nodes at most; this one has {len(seen)}. Split it into parts.")
    edges, dropped = [], 0
    for raw in given.get("edges") or []:
        a, b = tidy(raw.get("from"), 60), tidy(raw.get("to"), 60)
        for end in (a, b):
            if end not in seen:
                raise NotDrawn(f"An edge names '{end}', and no node has that id. The ids are: "
                               f"{', '.join(list(seen)[:20])}.")
        if a == b:
            dropped += 1
            continue
        label = tidy(raw.get("label"), 60)
        checked(label)
        edges.append({"from": a, "to": b, "label": label, "style": str(raw.get("style") or "solid")})
    if len(edges) > EDGES_MOST:
        raise NotDrawn(f"A diagram holds {EDGES_MOST} edges at most; this one has {len(edges)}.")
    checked(title, subtitle)
    nodes = list(seen.values())
    routed, wide, tall = laid_out(nodes, edges, across)

    svg = Svg()
    top = headed(svg, theme, title, subtitle, max(wide, 420), MARGIN, MARGIN - 6) if (title or subtitle) else MARGIN
    left = MARGIN + max(0.0, (max(420.0, wide) - wide) / 2) if (title or subtitle) else MARGIN
    dark = theme_name == "dark"

    def at(point: tuple[float, float]) -> tuple[float, float]:
        return point[0] + left, point[1] + top

    rank_of = {node.id: node.rank for node in nodes}
    ranks_in_all = max(rank_of.values()) + 1

    def seen(*idents: str) -> float:
        return arrived(progress, max(rank_of[ident] for ident in idents), ranks_in_all)

    for edge in routed:
        svg.fade = seen(edge["from"], edge["to"])
        points = [at(p) for p in edge["points"]]
        back = edge["turned"]
        # The line stops short of the box it points at, so the arrow's point is not buried in the line's end.
        tip = points[0] if back else points[-1]
        way = (1 if back else -1) * 7.0
        short = list(points)
        short[0 if back else -1] = (tip[0] + way, tip[1]) if across else (tip[0], tip[1] + way)
        dash = {"dashed": "7 5", "dotted": "2 5"}.get(edge["style"], "")
        svg.path(curve(short, across), stroke=theme["edge"], line=1.8, dash=dash)
        svg.polygon(head(tip, across, back), fill=theme["edge"], stroke=theme["edge"], line=1.0)
    # Labels sit on their arrows, each where it covers no box and no label already set down.
    kept_clear = [(at((node.x, node.y)), node.w / 2 + 3, node.h / 2 + 3) for node in nodes]
    pairs: dict[frozenset, int] = {}
    for edge in routed:
        if not edge["label"]:
            continue
        points = [at(p) for p in edge["points"]]
        a, b = points[(len(points) - 1) // 2], points[(len(points) - 1) // 2 + 1]
        # Two arrows between the same two boxes: one label nearer each end, so neither covers the other.
        pair = frozenset((edge["from"], edge["to"]))
        seen_before = pairs.get(pair, 0)
        pairs[pair] = seen_before + 1
        twins = sum(1 for other in routed if other["label"] and frozenset((other["from"], other["to"])) == pair)
        first = 0.5 if twins == 1 else (0.32 + 0.36 * seen_before / (twins - 1))
        text = edge["label"]
        half_w, half_h = (width(text, SMALL) + 14) / 2, 11.0
        mx, my = on_curve(a, b, first, across)
        for step in (0.0, -0.08, 0.08, -0.16, 0.16, -0.24, 0.24):
            x, y = on_curve(a, b, min(0.86, max(0.14, first + step)), across)
            if all(abs(x - cx) >= half_w + hw or abs(y - cy) >= half_h + hh for (cx, cy), hw, hh in kept_clear):
                mx, my = x, y
                break
        kept_clear.append(((mx, my), half_w + 2, half_h + 2))
        svg.fade = seen(edge["from"], edge["to"])
        svg.rect(mx - half_w, my - half_h, 2 * half_w, 2 * half_h, fill=theme["page"], rx=6, stroke=theme["rule"],
                 line=1)
        svg.text(mx, my, text, SMALL, theme["soft"])
    for node in nodes:
        svg.fade = seen(node.id)
        x, y = at((node.x, node.y))
        fill, stroke, ink = TINTS[node.color][1 if dark else 0] if node.color in TINTS else \
            (theme["card"], theme["edge"], theme["ink"])
        w, h = node.w, node.h
        if node.shape == "diamond":
            svg.polygon([(x, y - h / 2), (x + w / 2, y), (x, y + h / 2), (x - w / 2, y)], fill=fill, stroke=stroke,
                        line=1.8)
        elif node.shape == "circle":
            svg.circle(x, y, w / 2, fill=fill, stroke=stroke, line=1.8)
        elif node.shape == "note":
            fold = 14
            svg.polygon([(x - w / 2, y - h / 2), (x + w / 2 - fold, y - h / 2), (x + w / 2, y - h / 2 + fold),
                         (x + w / 2, y + h / 2), (x - w / 2, y + h / 2)], fill=fill, stroke=stroke, line=1.5)
            svg.path(f"M{n(x + w / 2 - fold)},{n(y - h / 2)} V{n(y - h / 2 + fold)} H{n(x + w / 2)}", stroke=stroke,
                     line=1.5)
        else:
            radius = {"box": 6.0, "round": 14.0, "pill": h / 2}[node.shape if node.shape in ("box", "round", "pill")
                                                                 else "box"]
            svg.rect(x - w / 2, y - h / 2, w, h, fill=fill, rx=radius, stroke=stroke, line=1.8)
        label_h = len(node.lines) * FONT * LEADING
        notes_h = len(node.notes) * SMALL * LEADING + 5 if node.notes else 0
        svg.lines(x, y - notes_h / 2, node.lines, FONT, ink, bold=True, leading=LEADING)
        if node.notes:
            svg.lines(x, y + label_h / 2 + 2.5, node.notes, SMALL, ink if node.color in TINTS else theme["soft"],
                      leading=LEADING)
    svg.fade = 1.0
    total_w = max(wide, 420.0 if (title or subtitle) else 0.0) + 2 * MARGIN
    total_h = top + tall + MARGIN
    return svg.done(total_w, total_h, theme["page"]), total_w, total_h, {
        "nodes": len(nodes), "edges": len(edges), "loops_left_out": dropped}
