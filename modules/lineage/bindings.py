"""Resolve declarations, preserve conflicts and assemble disjoint event components."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from modules.backtest.history import selected
from modules.backtest.population import Point
from modules.sensitivity.analysis import evidence_hash

from .events import ACTORS, require
from .settings import MAX_MEMBERS, MAX_WORK

BEFORE, AFTER = "before", "after"


def _side(actor, action):
    if actor == "helper":
        return AFTER if action == "extract" else BEFORE
    return BEFORE if actor == "caller_before" else AFTER


def _pairs(history, imports):
    revisions = history["revisions"]
    by_sha = {r["commit_sha"]: i for i, r in enumerate(revisions)}
    for number, source in enumerate(imports):
        for event in source["events"]:
            cut = by_sha.get(event["child"])
            reason = event["issue"]
            if not cut:
                reason = "outside_history" if cut is None else "parent_outside_history"
            elif event["parent"] and revisions[cut - 1]["commit_sha"] != event["parent"]:
                reason = "not_first_parent"
            yield number, source["adapter"], event, cut, reason


def _file_index(frame, loc, mode, history):
    path = loc["path"]
    if mode == "benchmark":
        options = [p for p in frame.files if ("/" + p).endswith("/" + path)]
        if len(options) > 1:
            return None, "ambiguous_path"
        if not options:
            return None, "path_missing"
        path = options[0]
    if not selected(path, history["include"], history["exclude"]):
        return None, "outside_scope"
    if not path.lower().endswith(".py"):
        return None, "unsupported_language"
    if path not in frame.files:
        return None, "path_missing"
    index = frame.files[path]
    file = history["files"][index]
    if file["status"] != "complete":
        return None, file["status"] + "_" + file["reason"]
    return index, None


def plan(history, imports, frames):
    """Resolve paths before opening site evidence. No fuzzy file or name fallback."""
    requests, attempts = defaultdict(set), []
    cache, work = {}, 0
    for number, mode, event, cut, reason in _pairs(history, imports):
        paths = {}
        if not reason:
            for actor in ACTORS:
                loc = event[actor]
                rev = cut - int(_side(actor, event["action"]) == BEFORE)
                key = rev, loc["path"], mode
                if key not in cache:
                    work += len(frames[rev].files) if mode == "benchmark" else 1
                    require(work <= MAX_WORK, "Too many event paths. Narrow the history.")
                    cache[key] = _file_index(frames[rev], loc, mode, history)
                index, issue = paths[actor] = cache[key]
                if not issue:
                    name = loc["qualified_name"]
                    requests[index].add(name.rsplit(".", 1)[-1] if name else loc["end_line"])
        attempts.append((number, mode, event, cut, reason, paths))
    return requests, attempts


@dataclass(slots=True)
class Syntax:
    records: dict
    points: dict
    files: dict

    def get(self, point):
        return self.records[point.file, point.offset]


def index_syntax(catalog, frames):
    records, points = {}, {}
    files = {f["file"]: f for f in catalog}
    for file in catalog:
        for record in file["functions"]:
            records[file["file"], record["offset"]] = record
    previous = None
    for frame in frames:
        if frame is not previous:
            for p in frame.points:
                if (p.file, p.offset) in records:
                    points[p.file, p.offset] = p
        previous = frame
    return Syntax(records, points, files)


def _locate(index, loc, mode, syntax):
    item = syntax.files[index]
    if item["reason"]:
        return None, item["reason"]
    name, start, end = loc["qualified_name"], loc["start_line"], loc["end_line"]
    options, named = [], False
    for record in item["functions"]:
        point = syntax.points[index, record["offset"]]
        row = point.row
        if (
            name is not None
            and name != row["qualified_name"]
            and not (mode == "refactoringminer" and name == row["name"])
        ):
            continue
        named = True
        if mode != "benchmark" and (
            end != row["end_line"]
            or start != row["start_line"]
            and not (mode == "refactoringminer" and start == record["def_line"])
        ):
            continue
        options.append(point)
    if not options:
        missing = {
            reason
            for other, low, high, reason in item["omitted"]
            if (
                other == name
                or mode == "refactoringminer"
                and name in (None, other.rsplit(".", 1)[-1])
            )
            and (start is None or start == low and end == high)
        }
        if len(missing) == 1:
            return None, next(iter(missing))
        return None, "span_mismatch" if named else "missing_declaration"
    if len(options) != 1:
        return None, "ambiguous_declaration"
    point = options[0]
    if point.candidate.symbol.positional:
        return point, "duplicate_symbol"
    if not point.row["body_sha256"]:
        return point, "body_unavailable"
    if not point.row["metrics"]["nloc"]:
        return point, "size_unavailable"
    return point, syntax.get(point)["reason"]


def _pair_witness(points, extracting, syntax):
    """Blind to the review vote, costs, siblings and all future observations."""

    def counts(actor):
        return Counter(s["sha256"] for s in syntax.get(points[actor])["sites"])

    before, after, helper = (counts(actor) for actor in ACTORS)
    rich, lean = (before, after) if extracting else (after, before)
    return any(
        rich[key] == helper[key] == 1 and not lean[key] for key in rich.keys() & helper.keys()
    )


def _bind(spec, links, syntax):
    number, mode, event, cut, reason, paths = spec
    attempt = {
        "source": number,
        "event_id": event["id"],
        "action": event["action"],
        "review": event["review"],
        "cut": cut,
        "bindings": {},
        "problems": [],
        "caller_basis": None,
        "helper_basis": None,
        "direct_call_lines": [],
        "status": "unresolved",
        "group": None,
        "pair_witness": None,
    }
    problems = attempt["problems"]
    if reason:
        problems.append(reason)
        return attempt, {}
    points = {}
    for actor, (index, issue) in paths.items():
        p = None
        if not issue:
            p, issue = _locate(index, event[actor], mode, syntax)
        attempt["bindings"][actor] = {"ref": p.ref if p else None, "reason": issue}
        if issue:
            problems.append(f"{actor}.{issue}")
        if p:
            points[actor] = p
    if len({p.row["path"] for p in points.values()}) > 1:
        problems.append("cross_file")
    edge = links[cut - 1]
    extracting = event["action"] == "extract"
    if "caller_before" in points and "caller_after" in points:
        a, b = points["caller_before"], points["caller_after"]
        other, basis = edge.forward.get(a, (a, "symbol"))
        attempt["caller_basis"] = basis
        if other is not b:
            problems.append("caller_identity_conflict")
    if "helper" in points:
        h = points["helper"]
        direction = edge.backward if extracting else edge.forward
        partner, basis = direction.get(h, (h, "symbol"))
        attempt["helper_basis"] = basis
        if partner is not None:
            problems.append("helper_has_counterpart")
        elif basis not in ("no_unique_counterpart", "duplicate_body"):
            problems.append("helper_" + basis)
        caller = points.get("caller_after" if extracting else "caller_before")
        if caller:
            if caller is h:
                problems.append("self_relation")
            key = evidence_hash({"target": h.row["qualified_name"]})
            attempt["direct_call_lines"] = [
                line for line, sha in syntax.get(caller)["calls"] if sha == key
            ]
    if not problems:
        attempt["status"] = "bound"
        attempt["pair_witness"] = _pair_witness(points, extracting, syntax)
    return attempt, points


@dataclass(slots=True)
class Component:
    cut: int
    identifier: str
    action: str
    attempts: list[int]
    # One row per distinct caller pair and helper. Directions can coexist.
    callers: dict[Point, Point]
    helpers: dict[str, set[Point]]
    relations: set[tuple[str, Point, Point, Point]]

    def members(self, side):
        points = self.callers if side == BEFORE else self.callers.values()
        roles = {p: "caller" for p in points}
        roles.update({p: "helper" for p in self.helpers[side]})
        return dict(sorted(roles.items(), key=lambda pair: pair[0].ref))


def _components(rows):
    """Union by shared endpoints within one transition, including partial bindings."""
    roots = {i: i for i, _ in rows}
    owners = {}

    def find(i):
        while i != roots[i]:
            roots[i] = roots[roots[i]]
            i = roots[i]
        return i

    for i, endpoints in rows:
        for token in endpoints:
            if token in owners:
                roots[find(i)] = find(owners[token])
            else:
                owners[token] = i
    result = defaultdict(list)
    for i, _ in rows:
        result[find(i)].append(i)
    return list(result.values())


def _one_component(cut, ids, attempts, bound, child):
    actions = {attempts[i]["action"] for i in ids}
    action = next(iter(actions)) if len(actions) == 1 else "mixed"
    relations = set()
    for i in ids:
        if attempts[i]["status"] == "bound":
            points = bound[i]
            relations.add((attempts[i]["action"], *(points[k] for k in ACTORS)))
    callers = {a: b for _, a, b, _ in relations}
    helpers = {BEFORE: set(), AFTER: set()}
    for kind, _, _, h in relations:
        helpers[_side("helper", kind)].add(h)
    require(
        len(callers) + sum(map(len, helpers.values())) <= MAX_MEMBERS, "Event group is too large"
    )
    incomplete = any(attempts[i]["status"] != "bound" for i in ids)
    # A stable ID cannot depend on ordering, unrelated events or a future file.
    identity = sorted((t, a.ref, b.ref, h.ref) for t, a, b, h in relations)
    payload = {"child": child, "relations": identity}
    if incomplete:
        payload["unresolved"] = sorted(
            [attempts[i]["source"], attempts[i]["event_id"]] for i in ids
        )
    key = evidence_hash(payload)
    for i in ids:
        attempts[i]["group"] = key
        if attempts[i]["status"] == "bound":
            attempts[i]["status"] = "withheld" if incomplete else "measured"
            if incomplete:
                attempts[i]["problems"].append("incomplete_component")
    return Component(cut, key, action, ids, callers, helpers, relations)


def resolve(history, specs, links, syntax):
    attempts, bound = [], []
    equivalent = defaultdict(list)
    work = 0
    for i, spec in enumerate(specs):
        for index, issue in spec[-1].values():
            if not issue:
                item = syntax.files[index]
                work += len(item["functions"]) + len(item["omitted"])
        require(work <= MAX_WORK, "Too many declaration comparisons. Narrow the event set.")
        row, points = _bind(spec, links, syntax)
        attempts.append(row)
        bound.append(points)
        if len(points) == 3:
            equivalent[row["cut"], row["action"], *(points[a] for a in ACTORS)].append(i)

    # A human refusal is retained with the detector claim it contradicts.
    # An unreviewed duplicate may never overrule a refusal or count twice.
    for ids in equivalent.values():
        votes = {attempts[i]["review"] for i in ids}
        if votes & {"rejected", "uncertain"}:
            for i in ids:
                attempt = attempts[i]
                if len(votes) > 1:
                    attempt["problems"].append("disagreement")
                attempt["status"] = "rejected" if attempt["review"] == "rejected" else "withheld"
    rows = []
    for i, attempt in enumerate(attempts):
        if attempt["review"] in ("rejected", "uncertain"):
            attempt["status"] = "rejected" if attempt["review"] == "rejected" else "withheld"
        if attempt["status"] in ("withheld", "rejected"):
            continue
        cut, action = attempt["cut"], attempt["action"]
        endpoints = []
        if attempt["bindings"]:
            for actor in ACTORS:
                side = _side(actor, action)
                if actor in bound[i]:
                    endpoints.append((cut, side, bound[i][actor]))
                # Preserve the declared endpoint as well as a verified binding.
                # A wrong span for one edge of a shared helper must not let
                # another caller silently publish a partial component.
                loc = specs[i][2][actor]
                start = loc["start_line"] if specs[i][1] == "refactoringminer" else None
                endpoints.append((cut, side, loc["path"], loc["qualified_name"], start))
        rows.append((i, endpoints))
    groups = []
    for ids in _components(rows):
        cut = attempts[ids[0]]["cut"]
        child = specs[ids[0]][2]["child"]
        groups.append(_one_component(cut, ids, attempts, bound, child))
    return attempts, sorted(groups, key=lambda group: (group.cut or 0, group.identifier))
