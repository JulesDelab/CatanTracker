"""Split whole physical games. This module also runs inside generated notebooks."""

from pathlib import Path
from random import Random


def assign_games(rows, train_percent=None, seed=42):
    """Assign train/val to mutable manifest rows, preserving test games and input order."""
    assignments = {}
    for row in rows:
        key, split = row["group_id"], row["split"]
        if split not in ("train", "val", "test") or assignments.setdefault(key, split) != split:
            raise ValueError("Invalid or conflicting physical game splits.")
    if train_percent is None:
        return assignments
    if type(train_percent) is not int or not 1 <= train_percent <= 99:
        raise ValueError("Training percentage must be a whole number from 1 to 99.")
    if type(seed) is not int or not 0 <= seed <= 2147483647:
        raise ValueError("Use a nonnegative integer split seed up to 2147483647.")
    groups = sorted(key for key, split in assignments.items() if split != "test")
    if len(groups) < 2:
        raise ValueError("Review examples from at least two independent non-test games to split by game.")
    Random(seed).shuffle(groups)
    count = max(1, min(len(groups) - 1, (len(groups) * train_percent + 50) // 100))
    for index, key in enumerate(groups):
        assignments[key] = "train" if index < count else "val"
    for row in rows:
        row["split"] = assignments[row["group_id"]]
    return assignments


def detector_lists(root, folder, rows):
    """YOLO resolves labels beside each original image, regardless of the list it is in."""
    lists = {}
    for split in ("train", "val"):
        paths = [str((root / (row.get("export_path") or row["path"])).resolve())
                 for row in rows if row["split"] == split]
        path = folder / (split + ".txt")
        path.write_text("\n".join(paths) + "\n", encoding="utf-8")
        lists[split] = str(path)
    return lists
