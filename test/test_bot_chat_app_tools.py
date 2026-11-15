"""App tools in a Bot's own chat (``kiro_crew.bot_chat_app_tools``).

Each guarantee below has one test, and the one-line change that reddens it:

* grant mounts: an app holding the ``tools`` scope mounts its offer on a ticked Bot's
  chat spec with the label ``dashboard:<slot>`` -- drop ``mounted[alias] = entry``;
* preview gate: preview off mounts nothing -- make ``preview_on`` return True;
* scope gate: no approved ``tools`` scope mounts nothing -- drop the
  ``BOT_SCOPE_TOOLS in app_bot_scopes(app)`` half of ``_app_reaches``;
* per Bot: a Bot the owner did not tick mounts nothing -- drop the
  ``slug in app_granted_bots(app)`` half of ``_app_reaches``;
* offer gate: a server not offered by the app's own agent mounts nothing -- drop
  ``if item["agent"] in own`` in ``_offers``;
* platform wins: a same-named platform server is not replaced -- drop ``if alias in mounted``;
* namespace: two apps offering the same slash-named server keep one alias each --
  alias the whole ``<app>:<server>`` key again in ``bot_servers``;
* array hosts: ``session_mcp_projection`` carries it for the conductor and only for
  it -- drop its ``_crewmate_conductor_spec`` call / the agent check there;
* the manifest scope parses -- drop ``"tools"`` from ``BOT_SCOPE_NAMES``;
* LTS: the preview reads off under the edition lock whatever is stored -- drop the
  ``feature_previews(previews)`` line in ``preview_on``;
* registered name: an offer whose agent declares its own ``name`` finds that agent's
  rendered spec -- return the stem instead of ``names[item["agent"]]`` in ``_offers``;
* a change: a Bot chat that lost a server starts a fresh conversation, one that
  gained one reloads -- swap ``lost`` and ``changed`` in ``after_app_change``;
* an app update that changes a server's entry for the same Bots reloads them -- make
  ``after_app_change`` skip a chat whose server names did not change;
* unticking after the preview went off still starts the chat afresh, and a switch of
  the preview reconciles -- judge from ``bot_servers`` instead of ``_MOUNTED`` / drop
  the ``after_app_change`` call in ``on_preview_change``;
* unticking a Bot on the owner route starts its chat afresh -- drop the route's
  ``after_app_change`` call;
* a registry update of an installed app (plain and streaming) and a trust revoke
  that disables the app reach Bot chats -- drop the ``_reach_bot_chats`` call in
  either registry handler / the ``after_app_change`` call after the revoke's disable;
* a reload skips a chat whose fresh start is queued (disable then enable), so one chat
  never spawns two agent processes at once -- drop the ``_pending_discard...`` guard;
* the fresh start is the queued no-replay discard -- drop the
  ``slot._pending_discard_conversation_key = ...`` line.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from kiro_crew import bot_chat_app_tools as tools
from kiro_crew.apps import bot_grants

APP = "team-app"
SLOT = "member-atlas.memory-member-atlas-1"
KEY = f"dashboard:{SLOT}"
ENTRY = {"command": "python3", "args": ["/a/server.py"], "x-kirocrew-session-label": True}
BASE = {"tools": ["fs_read", "@kirocrew-core"], "mcpServers": {"kirocrew-core": {"command": "k"}}}


@pytest.fixture(autouse=True)
def _fresh_record(_floor_monkeypatch):
    """Each test starts with no Bot chat recorded as running.

    Patched through ``_floor_monkeypatch`` so a test's ``monkeypatch.undo()``
    cannot put the module's real record back under it.
    """
    _floor_monkeypatch.setattr(tools, "_MOUNTED", {})


@pytest.fixture
def world(monkeypatch):
    """One enabled app offering ``team`` from its agent ``lead``, the Bot ``atlas`` ticked."""
    state = {
        "preview": True,
        "scopes": {"tools"},
        "ticked": ("atlas",),
        "offers": [("lead", "team")],
        "entry": ENTRY,
    }
    monkeypatch.setattr(tools, "preview_on", lambda cfg=None: state["preview"])
    monkeypatch.setattr(tools, "_app_names", lambda: [APP])
    monkeypatch.setattr(tools, "_offers", lambda app: list(state["offers"]))
    monkeypatch.setattr(tools, "_rendered_entry", lambda *a: dict(state["entry"]))
    monkeypatch.setattr(bot_grants, "app_bot_scopes", lambda app: frozenset(state["scopes"]))
    monkeypatch.setattr(bot_grants, "app_granted_bots", lambda app: tuple(state["ticked"]))
    import kiro_crew.members as members

    monkeypatch.setattr(
        members,
        "member_identity_for_session",
        lambda key: {"slug": key.split("member-")[1].split(".")[0], "name": "Atlas"},
    )
    return state


def test_a_ticked_bot_chat_mounts_the_offer_with_its_label(world):
    out = tools.conductor_session_spec(dict(BASE), KEY)
    entry = out["mcpServers"][f"{APP}:team"]
    assert f"@{APP}:team" in out["tools"]
    assert entry["env"]["KIROCREW_SESSION_LABEL"] == KEY
    assert "x-kirocrew-session-label" not in entry
    assert BASE["mcpServers"].keys() == {"kirocrew-core"}  # the shared spec is not written


def test_preview_off_mounts_nothing(world):
    world["preview"] = False
    assert tools.conductor_session_spec(dict(BASE), KEY) == BASE


def test_without_the_approved_tools_scope_nothing_mounts(world):
    world["scopes"] = {"read", "wake"}
    assert tools.conductor_session_spec(dict(BASE), KEY) == BASE


def test_a_bot_the_owner_did_not_tick_mounts_nothing(world):
    world["ticked"] = ("nova",)
    assert tools.conductor_session_spec(dict(BASE), KEY) == BASE


def test_only_a_server_the_apps_own_agent_declares_is_offered(tmp_path, monkeypatch):
    from kiro_crew.apps import bridges_sources
    from kiro_crew.apps.manifest import AppManifest

    (tmp_path / "agents").mkdir()
    (tmp_path / "agents" / "lead.json").write_text('{"description": "x"}', encoding="utf-8")
    manifest = AppManifest.from_dict(
        {
            "name": APP,
            "version": "1.0.0",
            "agents": ["agents/lead.json"],
            "contributes": {
                "botChatServers": [
                    {"agent": "lead", "server": "team"},
                    {"agent": "someone-else", "server": "x"},
                ]
            },
        }
    )
    monkeypatch.setattr(bridges_sources, "_registration_source", lambda name: (manifest, tmp_path))
    assert tools._offers(APP) == [("lead", "team")]


def test_an_offer_finds_the_agent_by_the_name_its_spec_declares(tmp_path, monkeypatch):
    from kiro_crew.apps import bridges_sources
    from kiro_crew.apps.manifest import AppManifest

    (tmp_path / "agents").mkdir()
    (tmp_path / "agents" / "lead.json").write_text('{"name": "custom-lead"}', encoding="utf-8")
    manifest = AppManifest.from_dict(
        {
            "name": APP,
            "version": "1.0.0",
            "agents": ["agents/lead.json"],
            "contributes": {"botChatServers": [{"agent": "lead", "server": "team"}]},
        }
    )
    monkeypatch.setattr(bridges_sources, "_registration_source", lambda name: (manifest, tmp_path))
    assert tools._offers(APP) == [("custom-lead", "team")]


def test_the_preview_reads_off_under_the_lts_lock(monkeypatch):
    from kiro_crew import edition_locks

    cfg = SimpleNamespace(dashboard=SimpleNamespace(feature_previews={tools.PREVIEW: True}))
    monkeypatch.setattr(edition_locks, "local_enable_locked", lambda name: False)
    assert tools.preview_on(cfg) is True
    monkeypatch.setattr(edition_locks, "local_enable_locked", lambda name: True)
    assert tools.preview_on(cfg) is False


def test_a_platform_server_of_the_same_name_wins(world, monkeypatch):
    monkeypatch.setattr(tools, "bot_servers", lambda slug: {"kirocrew-core": dict(ENTRY)})
    out = tools.conductor_session_spec(dict(BASE), KEY)
    assert out["mcpServers"]["kirocrew-core"] == {"command": "k"}


def test_two_apps_offering_a_slash_named_server_each_keep_their_own(world, monkeypatch):
    monkeypatch.setattr(tools, "_app_names", lambda: ["app-a", "app-b"])
    monkeypatch.setattr(tools, "_offers", lambda app: [("lead", "vendor/inbox")])
    monkeypatch.setattr(tools, "_rendered_entry", lambda app, *a: {**ENTRY, "args": [app]})
    out = tools.bot_servers("atlas")
    assert out == {
        "app-a:vendor-inbox": {**ENTRY, "args": ["app-a"]},
        "app-b:vendor-inbox": {**ENTRY, "args": ["app-b"]},
    }


def test_array_host_projection_carries_it_for_the_conductor_only(world, monkeypatch):
    from kiro_crew.acp import session_mcp

    monkeypatch.setattr(
        session_mcp, "_session_spec_and_snapshot_for", lambda agent, wd: (dict(BASE), None)
    )
    projection = session_mcp.session_mcp_projection("kirocrew-mate-conductor", session_key=KEY)
    assert f"{APP}:team" in projection.agent_spec["mcpServers"]
    other = session_mcp.session_mcp_projection("kiro_default", session_key=KEY)
    assert f"{APP}:team" not in (other.agent_spec or {}).get("mcpServers", {})


def test_the_manifest_declares_the_tools_scope():
    from kiro_crew.apps.manifest_sections import Permissions

    assert Permissions.from_dict({"bots": ["tools", "nope"]}).bots == ["tools"]


def test_manifest_offer_round_trips_and_a_bad_shape_is_an_error():
    from kiro_crew.apps.manifest_contributes import Contributes

    good = Contributes.from_dict({"botChatServers": [{"agent": "lead", "server": "team"}]})
    assert good.to_dict()["botChatServers"] == [{"agent": "lead", "server": "team"}]
    assert good.validate() == []
    bad = Contributes.from_dict({"botChatServers": [{"agent": "lead"}]})
    assert any("botChatServers" in e for e in bad.validate())


def _watch(monkeypatch):
    seen: dict[str, list[list[str]]] = {"reload": [], "fresh": []}
    monkeypatch.setattr(tools, "schedule_reload", lambda state, slugs: seen["reload"].append(slugs))

    async def _fresh(state, slugs):
        seen["fresh"].append(list(slugs))
        return list(slugs)

    monkeypatch.setattr(tools, "fresh_bot_chats", _fresh)
    return seen


NOVA_KEY = "dashboard:member-nova.memory-member-nova-1"


@pytest.mark.asyncio
async def test_a_change_starts_lost_bots_afresh_and_reloads_gained_ones(world, monkeypatch):
    seen = _watch(monkeypatch)
    tools.conductor_session_spec(dict(BASE), KEY)  # atlas, ticked: runs with the server
    tools.conductor_session_spec(dict(BASE), NOVA_KEY)  # nova, not ticked: runs without
    world["ticked"] = ("nova",)
    await tools.after_app_change(object())
    assert seen == {"reload": [["nova"]], "fresh": [["atlas"]]}


@pytest.mark.asyncio
async def test_a_disabled_app_starts_its_bots_afresh(world, monkeypatch):
    seen = _watch(monkeypatch)
    tools.conductor_session_spec(dict(BASE), KEY)
    world["scopes"] = set()  # ``app_bot_scopes`` is empty for a disabled app
    await tools.after_app_change(object())
    assert seen == {"reload": [], "fresh": [["atlas"]]}


@pytest.mark.asyncio
async def test_an_update_that_changes_a_server_entry_reloads_the_same_bots(world, monkeypatch):
    seen = _watch(monkeypatch)
    tools.conductor_session_spec(dict(BASE), KEY)
    world["entry"] = {**ENTRY, "args": ["/a/server-v2.py"]}
    await tools.after_app_change(object())
    assert seen == {"reload": [["atlas"]], "fresh": []}
    await tools.after_app_change(object())  # recorded: no second reload
    assert seen == {"reload": [["atlas"]], "fresh": []}


@pytest.mark.asyncio
async def test_unticking_after_the_preview_went_off_still_starts_the_chat_afresh(
    world, monkeypatch
):
    seen = _watch(monkeypatch)
    tools.conductor_session_spec(dict(BASE), KEY)
    world["preview"] = False
    world["ticked"] = ()
    await tools.after_app_change(object())
    assert seen == {"reload": [], "fresh": [["atlas"]]}


@pytest.mark.asyncio
async def test_switching_the_preview_off_reconciles_a_live_bot_chat(world, monkeypatch):
    seen = _watch(monkeypatch)
    tools.conductor_session_spec(dict(BASE), KEY)
    world["preview"] = False
    other = SimpleNamespace(touched=lambda *p: False)
    await tools.on_preview_change(object(), other)
    assert seen == {"reload": [], "fresh": []}
    flip = SimpleNamespace(touched=lambda *p: p == (f"dashboard.feature_previews.{tools.PREVIEW}",))
    await tools.on_preview_change(object(), flip)
    assert seen == {"reload": [], "fresh": [["atlas"]]}


@pytest.mark.asyncio
async def test_unticking_a_bot_on_the_owner_route_starts_its_chat_afresh(tmp_path, monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import make_mocked_request
    from chat_test_helpers import _make_state

    from kiro_crew.apps import manager_records
    from kiro_crew.apps.manager_records import InstalledApp
    from kiro_crew.apps.routes_bot_grants import handle_bot_grants

    # The real ticked-list store, so the route's untick is what takes the server away.
    monkeypatch.setattr(tools, "preview_on", lambda cfg=None: True)
    monkeypatch.setattr(tools, "_app_names", lambda: [APP])
    monkeypatch.setattr(tools, "_offers", lambda app: [("lead", "team")])
    monkeypatch.setattr(tools, "_rendered_entry", lambda *a: dict(ENTRY))
    monkeypatch.setattr(bot_grants, "app_bot_scopes", lambda app: frozenset({"tools"}))
    seen = _watch(monkeypatch)
    manager_records.app_dir(APP).mkdir(parents=True, exist_ok=True)
    manager_records._write_installed(
        APP, InstalledApp(name=APP, version="1.0.0", enabled=True, installedAt="2026-11-15T00:00Z")
    )
    bot_grants.set_app_granted_bots(APP, ["atlas"])
    tools._MOUNTED["atlas"] = tools._fingerprints(tools.bot_servers("atlas"))
    assert tools._MOUNTED["atlas"]  # atlas's chat runs with the app's server
    state = _make_state(tmp_path)
    state.owner_id = "U_OWNER"
    app = web.Application()
    app["state"] = state
    req = make_mocked_request(
        "PUT", f"/api/apps/{APP}/bot-grants", app=app, match_info={"name": APP}
    )
    req["app"] = ""
    req["user"] = "U_OWNER"

    async def _json():
        return {"bots": []}

    req.json = _json  # type: ignore[method-assign]
    resp = await handle_bot_grants(req)
    assert resp.status == 200 and json.loads(resp.body)["bots"] == []
    assert seen == {"reload": [], "fresh": [["atlas"]]}


@pytest.mark.asyncio
async def test_fresh_bot_chat_queues_a_no_replay_discard_on_its_slot(monkeypatch):
    import kiro_crew.dashboard.chat_turn.session_reset as reset

    armed: list[object] = []
    monkeypatch.setattr(reset, "_arm_pending_reset_retry", lambda state, slot: armed.append(slot))
    rows: list[tuple] = []
    slot = SimpleNamespace(
        key=SLOT,
        _pending_discard_conversation_key=None,
        _pending_discard_from_wake=True,
        append=lambda *row: rows.append(row),
    )
    monkeypatch.setattr(tools, "_live_slot", lambda state, slug: slot if slug == "atlas" else None)
    monkeypatch.setattr(
        "kiro_crew.dashboard.chat_utils.effective_session_key", lambda s: f"dashboard_{s.key}"
    )
    assert await tools.fresh_bot_chats(object(), ["atlas", "gone"]) == ["atlas"]
    assert slot._pending_discard_conversation_key == f"dashboard_{SLOT}"
    assert slot._pending_discard_from_wake is False
    assert armed and armed[0] is slot
    assert rows and rows[0][0] == "system"


@pytest.mark.asyncio
async def test_reload_reconnects_an_idle_chat_and_leaves_a_queued_fresh_start_alone(monkeypatch):
    import kiro_crew.dashboard.crewmate_worker_reload as reload_mod

    calls: list[tuple[str, str]] = []

    async def _reload(state, slot, *, notice):
        calls.append((slot.key, notice))
        return reload_mod.RELOADED

    monkeypatch.setattr(reload_mod, "reload_if_idle", _reload)
    slots = {
        "ada": SimpleNamespace(key="s-ada", _pending_discard_conversation_key=None),
        "uma": SimpleNamespace(key="s-uma", _pending_discard_conversation_key="dashboard_s-uma"),
    }
    monkeypatch.setattr(tools, "_live_slot", lambda state, slug: slots.get(slug))
    out = await tools.reload_bot_chats(object(), ["ada", "uma"])
    assert out == {"ada": reload_mod.RELOADED, "uma": tools.PENDING_FRESH}
    assert calls == [("s-ada", tools._RELOAD_NOTICE)]


@pytest.mark.parametrize("route", ["install", "install-stream"])
@pytest.mark.asyncio
async def test_a_registry_update_of_an_installed_app_reaches_bot_chats(
    tmp_path, monkeypatch, route
):
    from aiohttp.test_utils import TestClient, TestServer
    from apps_routes_coverage_helpers import APP as RAPP
    from apps_routes_coverage_helpers import _install, _make_app, _setup_env

    import kiro_crew.apps.routes as routes_mod

    _setup_env(tmp_path, monkeypatch)
    _install(tmp_path)
    calls: list[object] = []

    async def _after(state):
        calls.append(state)

    async def _registry_install(name, **kwargs):
        await kwargs["before_replace"]()
        return {"ok": True, "name": name}

    monkeypatch.setattr(tools, "after_app_change", _after)
    monkeypatch.setattr(routes_mod, "stop_app_backend", lambda n: None)
    monkeypatch.setattr(routes_mod, "start_app_backend", lambda n: None)
    monkeypatch.setattr(routes_mod, "git_unavailable_refusal", lambda n: None)
    monkeypatch.setattr(routes_mod, "install_from_registry", _registry_install)
    async with TestClient(TestServer(_make_app(dashboard_user="owner"))) as client:
        resp = await client.post(f"/api/apps/registry/{route}", json={"name": RAPP})
        assert resp.status in (200, 201), await resp.text()
        await resp.text()
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_revoking_trust_in_an_enabled_app_reaches_bot_chats(tmp_path, monkeypatch):
    from unittest.mock import patch

    import trusted_apps_api_helpers as trust

    monkeypatch.setenv("KIROCREW_HOME", str(tmp_path / "kirocrew-home"))
    (tmp_path / "kirocrew-home").mkdir()
    calls: list[object] = []

    async def _after(state):
        calls.append(state)

    monkeypatch.setattr(tools, "after_app_change", _after)
    trust._install(tmp_path, trust._APP, enabled=True)
    with patch("kiro_crew.dashboard.handlers.security._sel"):
        async with trust._client() as client:
            await client.post(f"/api/security/trusted-apps/{trust._APP}")
            resp = await client.delete(f"/api/security/trusted-apps/{trust._APP}")
            assert resp.status == 200, await resp.text()
            assert (await resp.json())["disabled"] is True
    assert len(calls) == 1
