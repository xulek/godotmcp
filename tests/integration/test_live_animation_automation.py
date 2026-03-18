from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from server.godot_client import GodotClient


pytestmark = pytest.mark.integration


async def _run(client: GodotClient, helpers: dict[str, Any]) -> None:
    await helpers["wait_for_bridge_ready"](client)
    await helpers["assert_methods_present"](
        client,
        {
            "scene.new",
            "scene.save_as",
            "animation.players.list",
            "animation.players.create",
            "animation.animations.list",
            "animation.animations.create",
            "animation.animations.remove",
            "animation.tracks.list",
            "animation.tracks.add",
            "animation.keys.insert",
            "animation.keys.clear_range",
            "animation.length.set",
            "animation.loop.set",
            "animation.preview.play",
            "animation.preview.stop",
        },
    )

    stamp = int(time.time())
    scene_path = f"res://.mcp_test/animation_surface_{stamp}.tscn"
    player_name = f"AnimPlayer_{stamp}"
    animation_name = f"Idle_{stamp}"

    await client.call("scene.new")
    created_player = await client.call("animation.players.create", {"parent_path": ".", "name": player_name})
    player_path = str(created_player.get("path", ""))
    assert player_path

    listed_players = await client.call("animation.players.list", {"start_path": "."})
    assert any(str(item.get("path", "")) == player_path for item in listed_players.get("items", []))

    created_animation = await client.call(
        "animation.animations.create",
        {"player_path": player_path, "animation_name": animation_name, "length": 1.0, "loop_mode": "none"},
    )
    assert str(created_animation.get("animation_name", "")) == animation_name

    listed_animations = await client.call("animation.animations.list", {"player_path": player_path})
    assert any(str(item.get("name", "")) == animation_name for item in listed_animations.get("items", []))

    added_track = await client.call(
        "animation.tracks.add",
        {
            "player_path": player_path,
            "animation_name": animation_name,
            "track_type": "value",
            "track_path": "../:process_priority",
        },
    )
    track_index = int(added_track.get("track_index", -1))
    assert track_index >= 0

    inserted_key = await client.call(
        "animation.keys.insert",
        {
            "player_path": player_path,
            "animation_name": animation_name,
            "track_index": track_index,
            "time": 0.25,
            "value": 7,
        },
    )
    assert int(inserted_key.get("key_index", -1)) >= 0

    listed_tracks = await client.call(
        "animation.tracks.list",
        {"player_path": player_path, "animation_name": animation_name},
    )
    tracks = listed_tracks.get("items", [])
    track_row = next((row for row in tracks if int(row.get("track_index", -1)) == track_index), None)
    assert track_row is not None
    assert int(track_row.get("key_count", 0)) >= 1

    cleared = await client.call(
        "animation.keys.clear_range",
        {
            "player_path": player_path,
            "animation_name": animation_name,
            "track_index": track_index,
            "time_from": 0.0,
            "time_to": 1.0,
            "include_edges": True,
        },
    )
    assert int(cleared.get("removed_count", 0)) >= 1

    # Reinsert one key before preview to avoid AnimationMixer warning on empty value tracks.
    reinserted_key = await client.call(
        "animation.keys.insert",
        {
            "player_path": player_path,
            "animation_name": animation_name,
            "track_index": track_index,
            "time": 0.0,
            "value": 7,
        },
    )
    assert int(reinserted_key.get("key_index", -1)) >= 0

    length_set = await client.call(
        "animation.length.set",
        {"player_path": player_path, "animation_name": animation_name, "length": 2.0},
    )
    assert float(length_set.get("length", 0.0)) == 2.0

    loop_set = await client.call(
        "animation.loop.set",
        {"player_path": player_path, "animation_name": animation_name, "loop_mode": "linear"},
    )
    assert str(loop_set.get("loop_mode", "")) == "linear"

    played = await client.call("animation.preview.play", {"player_path": player_path, "animation_name": animation_name})
    assert played.get("playing") is True
    stopped = await client.call("animation.preview.stop", {"player_path": player_path})
    assert stopped.get("playing") is False

    removed = await client.call(
        "animation.animations.remove",
        {"player_path": player_path, "animation_name": animation_name},
    )
    assert removed.get("removed") is True

    saved = await client.call("scene.save_as", {"path": scene_path})
    assert str(saved.get("saved", "")) == scene_path


def test_live_animation_surface(client: GodotClient, live_helpers: dict[str, Any]) -> None:
    asyncio.run(_run(client, live_helpers))
