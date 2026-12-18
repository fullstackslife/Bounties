"""Shared Finder/Defender LLM invocation helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Optional

from src.common.constants import DEFENDER_REQUIRED, FINDER_REQUIRED
from src.common.db import connect, init_db, log_run
from src.common.llm import LLMClient, read_prompt


def run_structured_pass(
    *,
    db_path: Path | str,
    prompts_path: Path | str,
    targets: list[str],
    table: str,
    system_is_finder: bool,
    build_user_prompt: Callable[[Any, str], str],
    rules_only_fn: Callable[[Any, str], dict[str, Any]],
    no_llm: bool = False,
    llm: Optional[LLMClient] = None,
    stage_name: str = "ai_pass",
    extra_columns: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Generic Finder/Defender runner writing to finder_results or defender_results
    tables that use entity_id as primary key.
    """
    db_path = Path(db_path)
    system_prompt = read_prompt(prompts_path)
    client = llm or LLMClient()
    use_llm = client.enabled and not no_llm
    required = FINDER_REQUIRED if system_is_finder else DEFENDER_REQUIRED

    conn = connect(db_path)
    init_db(conn)
    conn.execute(f"DELETE FROM {table}")
    conn.commit()

    ok = failed = rules_only = 0
    for entity_id in targets:
        user_prompt = build_user_prompt(conn, entity_id)
        full_prompt = system_prompt + "\n\n---\n\n" + user_prompt
        if use_llm:
            parsed, raw, status = client.complete_json(system_prompt, user_prompt, required)
            if status == "ok" and parsed is not None:
                _insert_result(conn, table, entity_id, "ok", parsed, raw, full_prompt, system_is_finder)
                ok += 1
            else:
                parsed = rules_only_fn(conn, entity_id)
                status_label = "failed_fallback_rules" if not system_is_finder else "failed"
                if system_is_finder:
                    conn.execute(
                        f"""
                        INSERT OR REPLACE INTO {table}
                            (entity_id, status, result_json, raw_text, prompt_text)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (entity_id, "failed", None, raw, full_prompt),
                    )
                    failed += 1
                else:
                    _insert_result(
                        conn, table, entity_id, status_label, parsed, raw, full_prompt, False
                    )
                    failed += 1
        else:
            parsed = rules_only_fn(conn, entity_id)
            _insert_result(
                conn, table, entity_id, "rules_only", parsed, None, full_prompt, system_is_finder
            )
            rules_only += 1

    conn.commit()
    summary = {
        "targets": len(targets),
        "ok": ok,
        "failed": failed,
        "rules_only": rules_only,
        "llm_mode": use_llm,
    }
    log_run(conn, stage_name, f"{stage_name} complete", summary)
    conn.close()
    return summary


def _insert_result(
    conn,
    table: str,
    entity_id: str,
    status: str,
    parsed: Optional[dict[str, Any]],
    raw: Optional[str],
    prompt: str,
    is_finder: bool,
) -> None:
    if is_finder:
        conn.execute(
            f"""
            INSERT OR REPLACE INTO {table}
                (entity_id, status, result_json, raw_text, prompt_text)
            VALUES (?, ?, ?, ?, ?)
            """,
            (entity_id, status, json.dumps(parsed) if parsed else None, raw, prompt),
        )
    else:
        plaus = float((parsed or {}).get("plausibility") or 0)
        conn.execute(
            f"""
            INSERT OR REPLACE INTO {table}
                (entity_id, status, result_json, raw_text, prompt_text, plausibility)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (entity_id, status, json.dumps(parsed) if parsed else None, raw, prompt, plaus),
        )
