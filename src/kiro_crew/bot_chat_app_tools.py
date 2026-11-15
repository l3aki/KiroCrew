"""App tools in a Bot's own chat: the servers an app offers, on the Bots its owner ticked.

A Bot's chat runs on the shared ``kirocrew-mate-conductor``, which mounts only the
platform servers (``mate_worker.conductor_mcp_servers``). This module is the one
exception, and a superseding entry in ``docs/decisions`` must cover it (it narrows
the conductor rules there). It adds nothing unless ALL of these hold:

* the feature preview ``bot_chat_app_tools`` is on (always off on LTS);
* the app is installed and enabled;
* the app OFFERS the server in ``contributes.botChatServers`` (each ``{agent,
  server}`` names a server one of the app's own agents declares);
* the owner approved the app's ``tools`` Bot scope (``permissions.bots``, a staged
  grant: ``apps.bot_grants.app_bot_scopes``);
* the owner ticked THIS Bot for the app (``apps.bot_grants.app_granted_bots``).

The offered server joins this Bot's chat spec per session
(:func:`conductor_session_spec`), the way a Bot's worker gets its own spec per
session (``mate_worker.worker_session_spec``); the shared conductor file is never
written. Its entry carries ``KIROCREW_SESSION_LABEL = dashboard:<the chat's slot>``,
so the app's server knows which Bot is calling. Approvals stay the Bot's own:
nothing here grants a tool call.

A chat mounts its servers when its agent process starts, and that start is recorded,
so a change reaches a live chat through :func:`after_app_change`, which compares the
chat with its record: a Bot that loses a server starts a fresh conversation, so the
old tool names leave its context too; one whose servers were added or changed reloads
(same conversation).
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Iterable
from typing import Any

logger = logging.getLogger(__name__)

#: ``dashboard.feature_previews.<this>``.
PREVIEW = "bot_chat_app_tools"


def preview_on(cfg: Any = None) -> bool:
    """Whether the preview is on. Off on any read failure, and always off on LTS."""
    from kiro_crew.edition_locks import feature_previews

    try:
        if cfg is None:
            from kiro_crew.config.loader import KiroCrewConfig

            cfg = KiroCrewConfig.load()
        previews = getattr(getattr(cfg, "dashboard", None), "feature_previews", None)
    except Exception:  # noqa: BLE001 - an unread config is the preview off
        return False
    previews = feature_previews(previews)
    return isinstance(previews, dict) and previews.get(PREVIEW) is True


def _agent_stem(path: str) -> str:
    return path.rsplit("/", 1)[-1].removesuffix(".json")


def _offers(app: str) -> list[tuple[str, str]]:
    """``[(agent, server)]`` *app* offers to Bot chats, its own agents only. Blocking.

    *agent* is the name registration files the agent under: the ``name`` its spec
    declares, its file stem when it declares none (``bridges_agents._register_agents``).
    An offer names the agent by its file stem.
    """
    from kiro_crew.apps.bridges_sources import _registration_source
    from kiro_crew.apps.manager_lookup import _owner_json

    manifest, root = _registration_source(app)
    if manifest is None:
        return []
    names: dict[str, str] = {}
    for rel in map(str, manifest.agents):
        stem = _agent_stem(rel)
        data = _owner_json(root / rel)
        name = data.get("name", stem) if data else stem
        names[stem] = name if isinstance(name, str) and name else stem
    return [
        (names[item["agent"]], item["server"])
        for item in manifest.contributes.botChatServers
        if item["agent"] in names
    ]


def _app_reaches(app: str, slug: str) -> bool:
    """Whether *app* holds the approved ``tools`` scope AND the owner ticked Bot *slug*."""
    from kiro_crew.apps.bot_grants import BOT_SCOPE_TOOLS, app_bot_scopes, app_granted_bots

    # ``app_bot_scopes`` is empty for an app that is not installed and enabled.
    return BOT_SCOPE_TOOLS in app_bot_scopes(app) and slug in app_granted_bots(app)


def _app_names() -> list[str]:
    from kiro_crew.apps.manager import list_apps

    return [str(a.get("name") or "") for a in list_apps() if isinstance(a, dict)]


def _rendered_entry(app: str, agent: str, server: str) -> dict[str, Any] | None:
    """The server's entry in the app agent's RENDERED spec (paths resolved, governed)."""
    from kiro_crew.apps.bridges_sources import _kiro_agents_dir, _namespace, _safe_link_name

    path = _kiro_agents_dir() / f"{_safe_link_name(_namespace(app, agent))}.json"
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    servers = spec.get("mcpServers") if isinstance(spec, dict) else None
    entry = servers.get(server) if isinstance(servers, dict) else None
    return dict(entry) if isinstance(entry, dict) else None


def bot_servers(slug: str, cfg: Any = None) -> dict[str, dict[str, Any]]:
    """``{alias: entry}`` Bot *slug*'s chat mounts now. Empty with the preview off. Blocking."""
    from kiro_crew.mcp_utils import mcp_server_alias

    if not slug or not preview_on(cfg):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for app in _app_names():
        try:
            if not app or not _app_reaches(app, slug):
                continue
            for agent, server in _offers(app):
                entry = _rendered_entry(app, agent, server)
                if entry is not None:
                    # The server part is made slash-free first: aliasing the whole
                    # key would drop the ``<app>:`` namespace for ``vendor/inbox``.
                    out[f"{app}:{mcp_server_alias(server)}"] = entry
        except Exception:  # noqa: BLE001 - one bad app must not hide the rest
            logger.warning("bot chat tools: app %s unreadable", app, exc_info=True)
    return out


#: ``{Bot slug: {alias: entry fingerprint}}``: what each Bot chat's agent process was
#: last started with (:func:`conductor_session_spec`), servers or none. A change is
#: judged against this record, never against a reading taken under the current
#: preview flag or grants, so a revocation after the preview went off still lands.
#: In memory: a gateway restart starts every chat on a freshly built spec.
_MOUNTED: dict[str, dict[str, str]] = {}


def _fingerprints(servers: dict[str, dict[str, Any]]) -> dict[str, str]:
    return {alias: json.dumps(e, sort_keys=True, default=str) for alias, e in servers.items()}


def _slot_of(session_key: str) -> str:
    for prefix in ("dashboard_", "dashboard:"):
        if session_key.startswith(prefix):
            return session_key[len(prefix) :]
    return session_key


def conductor_session_spec(spec: dict[str, Any], session_key: str) -> dict[str, Any]:
    """*spec* (the shared conductor's) plus the app servers this Bot's chat mounts.

    Never raises and never narrows: anything unreadable answers *spec* unchanged. A
    platform server of the same name wins. The session-label marker is replaced by
    the label itself, so every harness hands the server the same caller. Blocking.
    """
    from kiro_crew.agent_sdk.agent_specs import stamp_session_label
    from kiro_crew.members import member_identity_for_session

    try:
        ident = member_identity_for_session(session_key)
        servers = bot_servers(ident["slug"]) if ident else {}
    except Exception:  # noqa: BLE001 - see the docstring
        logger.warning("bot chat tools for %s unreadable", session_key, exc_info=True)
        return spec
    if ident:
        _MOUNTED[ident["slug"]] = _fingerprints(servers)
    if not servers:
        return spec
    out = dict(spec)
    mounted = dict(out.get("mcpServers") or {})
    tools = list(out.get("tools") or [])
    label = f"dashboard:{_slot_of(session_key)}"
    for alias, entry in servers.items():
        if alias in mounted:
            continue
        mounted[alias] = stamp_session_label(entry, label)
        if "*" not in tools and f"@{alias}" not in tools:
            tools.append(f"@{alias}")
    out["mcpServers"] = mounted
    out["tools"] = tools
    return out


def _live_slot(state: Any, slug: str) -> Any:
    from kiro_crew.members import read_dm_binding

    binding = read_dm_binding(slug)
    return state._slots.get(binding["slot_key"]) if binding else None


#: :func:`reload_bot_chats` outcome for a chat whose queued fresh start covers it.
PENDING_FRESH = "pending_fresh"

_RELOAD_NOTICE = (
    "Session reloaded so this Bot's chat picks up the app tools its owner turned on. "
    "The conversation is kept."
)

_FRESH_NOTICE = (
    "App tools were taken off this Bot's chat, so its next turn starts a fresh "
    "conversation without them. The messages above stay here."
)


async def reload_bot_chats(state: Any, slugs: Iterable[str]) -> dict[str, str]:
    """Reload each Bot's live chat onto its spec now (idle) or at its turn end (busy).

    So a chat picks up an app server on its next turn. Never raises.
    """
    from kiro_crew.dashboard.crewmate_worker_reload import reload_if_idle

    out: dict[str, str] = {}
    for slug in slugs:
        try:
            slot = await asyncio.to_thread(_live_slot, state, slug)
            if slot is None:
                continue
            if getattr(slot, "_pending_discard_conversation_key", None) is not None:
                # A fresh start is already queued (an app disabled then enabled): its
                # spawn reads the new spec, and a reload beside it would start a second
                # agent process on the same chat at once.
                out[slug] = PENDING_FRESH
                continue
            out[slug] = await reload_if_idle(state, slot, notice=_RELOAD_NOTICE)
        except Exception:  # noqa: BLE001 - a missed reload leaves the next spawn to read it
            logger.warning("bot chat reload for %s failed", slug, exc_info=True)
    return out


async def fresh_bot_chats(state: Any, slugs: Iterable[str]) -> list[str]:
    """Queue a fresh conversation on each Bot's live chat; returns the Bots queued.

    For a server taken AWAY. A reload resumes the same conversation (``session/load``),
    and that history still names the removed tools, so the model keeps offering them.
    This queues the discard the ``reset_conversation`` directive queues
    (``slot._pending_discard_conversation_key``): it lands at the next idle turn
    boundary with ``replay=False``, and the next turn spawns on the narrowed spec with
    no memory of the old tools. The transcript stays in the tab. Never raises.
    """
    from kiro_crew.dashboard.chat_turn.session_reset import _arm_pending_reset_retry
    from kiro_crew.dashboard.chat_utils import effective_session_key

    queued: list[str] = []
    for slug in slugs:
        try:
            slot = await asyncio.to_thread(_live_slot, state, slug)
            # shortcut: a chat with no live slot keeps its resume pointer; every opened
            # Bot chat has a slot while the gateway runs, so only a restart lands here.
            if slot is None:
                continue
            slot._pending_discard_conversation_key = effective_session_key(slot)
            slot._pending_discard_from_wake = False
            slot.append("system", _FRESH_NOTICE, "msg msg-info")
            _arm_pending_reset_retry(state, slot)
            queued.append(slug)
        except Exception:  # noqa: BLE001 - a missed discard leaves the tools uncallable
            logger.warning("bot chat fresh start for %s failed", slug, exc_info=True)
    return queued


async def after_app_change(state: Any) -> None:
    """After a change that can move a Bot chat's app servers, bring each live chat in line.

    Each Bot chat is compared with what its agent process was started with
    (``_MOUNTED``): one that LOST a server starts a fresh conversation, one whose
    servers were added or whose entries changed (an app update) reloads. Called after
    an app is enabled, disabled, updated or uninstalled, a Bot is ticked or unticked,
    and the preview is switched. Never raises.
    """
    if state is None:
        return
    lost: list[str] = []
    changed: list[str] = []
    for slug, was in list(_MOUNTED.items()):
        try:
            now = _fingerprints(await asyncio.to_thread(bot_servers, slug))
        except Exception:  # noqa: BLE001 - the change has committed
            logger.warning("bot chat tools for %s unreadable", slug, exc_info=True)
            continue
        if now == was:
            continue
        (lost if was.keys() - now.keys() else changed).append(slug)
        _MOUNTED[slug] = now
    if lost:
        await fresh_bot_chats(state, lost)
    if changed:
        schedule_reload(state, changed)


async def on_preview_change(state: Any, change: Any) -> None:
    """Config applier: a flip of this preview reconciles every Bot chat."""
    if change.touched(f"dashboard.feature_previews.{PREVIEW}"):
        await after_app_change(state)


def schedule_reload(state: Any, slugs: list[str]) -> "asyncio.Task | None":
    """:func:`reload_bot_chats` as a task, kept alive on *state*."""
    if state is None or not slugs:
        return None
    try:
        task = asyncio.get_running_loop().create_task(reload_bot_chats(state, slugs))
    except RuntimeError:
        return None
    tasks = getattr(state, "_crewmate_reload_tasks", None)
    if not isinstance(tasks, set):
        tasks = set()
        state._crewmate_reload_tasks = tasks
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return task
