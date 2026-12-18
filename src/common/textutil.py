"""Shared text helpers. No em dashes in generated output."""

from __future__ import annotations

import re


def safe_text(text: str) -> str:
    return (
        (text or "")
        .replace("\u2014", "-")
        .replace("\u2013", "-")
        .replace("—", "-")
        .replace("–", "-")
    )


def slugify(name: str, fallback: str = "UNKNOWN") -> str:
    name = (name or fallback).strip()
    if "," in name:
        name = name.split(",", 1)[0].strip()
    parts = name.split()
    token = parts[0] if parts else fallback
    token = re.sub(r"[^A-Za-z0-9_-]+", "", token) or fallback
    return token.upper()
