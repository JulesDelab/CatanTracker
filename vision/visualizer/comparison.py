"""Score current-frame gameplay readings against a complete reviewed list of pieces."""


def reviewed_pieces(text, layout):
    if not isinstance(text, str):
        raise ValueError("Enter reviewed pieces as location and class, one per line.")
    if not text.strip():
        return None
    if text.strip().lower() == "empty":
        return {}
    result = {}
    for row in text.lower().splitlines():
        if not row.strip():
            continue
        parts = row.split()
        if len(parts) != 2:
            raise ValueError("Enter a board location and piece class on each line.")
        location, kind = parts[0].upper(), parts[1]
        valid = layout["edges"] if kind == "road" else layout["intersections"]
        if kind not in {"road", "settlement", "city"} or location not in valid or location in result:
            raise ValueError(f"Invalid or duplicate reviewed piece: {row}")
        result[location] = kind
    return result


def piece_comparison(board, expected):
    observed = {piece["edge_id"]: "road" for piece in board.get("roads", ())}
    observed.update({piece["vertex_id"]: piece["type"] or "unknown" for piece in board.get("buildings", ())})
    compared = None
    if expected is not None:
        compared = {name: [] for name in ("correct", "missed", "extra", "wrong_class")}
        for location in sorted(expected.keys() | observed.keys()):
            wanted, actual = expected.get(location), observed.get(location)
            key = ("correct" if wanted == actual else "extra" if wanted is None else
                   "missed" if actual is None else "wrong_class")
            compared[key].append({"location": location, "expected": wanted, "observed": actual})
    return {"alignment": board["status"], "visible": sum(v == "visible" for v in board.get("visibility", {}).values()),
            "observed": observed, "review": compared}
