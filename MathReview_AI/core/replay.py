def build_replay(items, verification):
    """Merge parsed steps (given + calculations) with verification rows into a sequential replay."""
    by_id = {row.get("step_id"): row for row in verification}
    replay = []
    for idx, item in enumerate(items, 1):
        sid = item.get("step_id", idx)
        kind = item.get("kind", "calculation")
        if kind == "given":
            replay.append({
                "step_id": sid,
                "kind": "given",
                "title": item.get("title", f"Step {sid}"),
                "submitted": item.get("text", ""),
                "expression": None,
                "status": "given",
                "actual_result": None,
                "actual_display": None,
                "claimed_display": item.get("claimed_display"),
                "reason": "Given information from your working.",
                "error_category": None,
                "tip": None,
                "depends_on_earlier_error": False,
                "earlier_error_step": None,
            })
            continue

        check = by_id.get(sid, {})
        replay.append({
            "step_id": sid,
            "kind": "calculation",
            "title": item.get("title", check.get("title", f"Step {sid}")),
            "submitted": item.get("text", ""),
            "expression": check.get("expression", item.get("expression", "")),
            "status": check.get("status", "unverifiable"),
            "actual_result": check.get("actual_result"),
            "actual_display": check.get("actual_display"),
            "claimed_display": check.get("claimed_display", item.get("claimed_display")),
            "reason": check.get("reason", ""),
            "error_category": check.get("error_category"),
            "tip": check.get("tip"),
            "depends_on_earlier_error": check.get("depends_on_earlier_error", False),
            "earlier_error_step": check.get("earlier_error_step"),
        })
    return replay
