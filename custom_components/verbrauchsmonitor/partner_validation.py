"""Validation helpers for contract-partner identifiers and display names."""


def normalize_partner_name(value: object) -> str:
    """Return a trimmed alphanumeric partner name or raise ``ValueError``.

    Unicode letters (including German umlauts and ß) and Unicode digits are
    accepted. Whitespace inside the name and punctuation are intentionally
    rejected to match the configuration rule: letters and/or digits only.
    """
    name = str(value or "").strip()
    if not name:
        raise ValueError("A contract partner name is required")
    if not name.isalnum():
        raise ValueError("A contract partner name may contain letters and digits only")
    return name
