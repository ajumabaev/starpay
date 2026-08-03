def clamp_page_size(page_size: int) -> int:
    return max(1, min(int(page_size or 20), 100))
