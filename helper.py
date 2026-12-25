def resolve_mode_from_csv(entry, merchant_name, current_mode, merchant_mode_map):
    """
    Returns updated mode based on CSV mapping. The longest matching merchant wins.
    Prints full transaction when updated or not found.
    """
    matches = [m for m in merchant_mode_map if m.lower() in merchant_name.lower()]
    if matches:
        csv_mode = merchant_mode_map[max(matches, key=len)]
        if current_mode != csv_mode:
            print(f"UPDATED: {entry}  ==>  {csv_mode}")
        return csv_mode

    print(f"NOT FOUND: {entry}")
    return current_mode
