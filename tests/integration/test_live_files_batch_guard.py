from __future__ import annotations

import asyncio
from typing import Any

import pytest

from server.godot_client import GodotClient, GodotRPCError


pytestmark = pytest.mark.integration


def _item_content(items: list[dict[str, Any]], path: str) -> str:
    for item in items:
        if str(item.get("path", "")) == path:
            return str(item.get("content", ""))
    raise AssertionError(f"Path not found in read batch: {path}")


async def _run(client: GodotClient, helpers: dict[str, Any], paths: dict[str, str]) -> None:
    await helpers["wait_for_bridge_ready"](client)
    await helpers["assert_methods_present"](client, {"filesystem.write_text_batch", "filesystem.read_text_batch"})

    initial = await client.call(
        "filesystem.write_text_batch",
        {
            "items": [
                {"path": paths["file_a"], "content": "A1", "overwrite": True},
                {"path": paths["file_b"], "content": "B1", "overwrite": True},
            ],
            "__confirmed": True,
        },
    )
    assert initial.get("ok") is True

    first_read = await client.call("filesystem.read_text_batch", {"paths": [paths["file_a"], paths["file_b"]]})
    first_items = first_read.get("items", [])
    assert _item_content(first_items, paths["file_a"]) == "A1"
    assert _item_content(first_items, paths["file_b"]) == "B1"

    with pytest.raises(GodotRPCError) as exc:
        await client.call(
            "filesystem.write_text_batch",
            {
                "items": [
                    {"path": paths["file_a"], "content": "A2", "overwrite": True},
                    {"path": paths["file_b"], "content": "B2", "overwrite": True},
                ]
            },
        )
    assert exc.value.code == -32030

    confirmed = await client.call(
        "filesystem.write_text_batch",
        {
            "items": [
                {"path": paths["file_a"], "content": "A2", "overwrite": True},
                {"path": paths["file_b"], "content": "B2", "overwrite": True},
            ],
            "__confirmed": True,
        },
    )
    assert confirmed.get("ok") is True

    second_read = await client.call("filesystem.read_text_batch", {"paths": [paths["file_a"], paths["file_b"]]})
    second_items = second_read.get("items", [])
    assert _item_content(second_items, paths["file_a"]) == "A2"
    assert _item_content(second_items, paths["file_b"]) == "B2"


def test_live_batch_read_write_and_guard(
    client: GodotClient,
    live_helpers: dict[str, Any],
    temp_paths: dict[str, str],
) -> None:
    asyncio.run(_run(client, live_helpers, temp_paths))
