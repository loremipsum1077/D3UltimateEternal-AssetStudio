"""One private test run: a staged overlay, a new throwaway save, and the build started on them.

    D3_SNO_DIR=<overlay>      the overlay (for a PS4-data build it also serves the PS4 pack)
    D3_SAVE_DIR=<new folder>  a save of its own, so no real hero or setting is touched
    D3_ASSET_STUDIO=1         the Cheats mod's `asset` test commands
    D3_LOAD_WORLD, D3_CLASS   the developer start: a throwaway hero straight into a world

The save gets mods.txt (the Player hideout mod on, which brings zones) and the overlay's zone
files in zones/. The hero starts in the world the writer's plan names (a monster's zone,
W_D3Mod_Zone_1), and once the game reports a hero in it (cheats/status.json) the plan's
commands go to cheats/commands.txt ("spawn AssetStudio_CinderWisp normal 12 0"): the Cheats
mod takes that file only then. Needs a build with the Cheats and Loose Files mods (NSD3Recomp
-DD3_MOD_CHEATS=1 -DD3_MOD_LOOSE_FILES=1). A PS4-data (desktop) build accepts the new save:
it holds only mods.txt, zones/ and cheats/.
"""
import json
import threading
import os
import subprocess
import time
from pathlib import Path

import library_index

from .overlay import read_manifest


def new_save(root=None):
    """A new, empty save folder under `root` (or the system's temporary folder)."""
    import tempfile
    base = Path(root) if root else Path(tempfile.gettempdir())
    library_index.outside_git(base)
    base.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="d3-studio-save-", dir=base))


def plan(overlay):
    manifest = read_manifest(overlay)
    if manifest is None:
        raise ValueError(f"{overlay} is not a staged studio overlay")
    return manifest.get("launch") or {}


def prepare(overlay, save, commands=None, mods=None):
    """Writes the save's mods.txt and zones; returns the commands to send once in game."""
    overlay, save = Path(overlay), Path(save)
    steps = plan(overlay)
    library_index.outside_git(save)
    if save.exists() and any(save.iterdir()):
        raise ValueError(f"{save} is not empty: a test run gets a new save")
    save.mkdir(parents=True, exist_ok=True)
    settings = {**(steps.get("mods") or {}), **(mods or {})}
    if settings:
        (save / "mods.txt").write_text("".join(f"{k} = {v}\n" for k, v in settings.items()))
    zones = save / "zones"
    for name in steps.get("zones") or {}:
        text = (overlay / f"{name}.zone.txt").read_text()
        zones.mkdir(exist_ok=True)
        (zones / f"{name}.txt").write_text(text)
    (save / "cheats").mkdir(exist_ok=True)
    return list(steps.get("commands") or []) if commands is None else list(commands)


def in_game(save):
    try:
        return bool(json.loads((Path(save) / "cheats" / "status.json").read_text()).get("in_game"))
    except (OSError, ValueError):
        return False


def send_when_in_game(proc, save, commands, timeout=300, poll=.5):
    """Sends `commands` once the game reports a hero in it, on a thread of its own."""
    def run():
        end = time.time() + timeout
        while time.time() < end and proc.poll() is None:
            if in_game(save):
                time.sleep(2)
                send(save, *commands)
                proc.studio_sent = True
                return
            time.sleep(poll)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


def environment(overlay, save, world="trOUT_Town", hero="monk", extra=None):
    env = dict(os.environ)
    env.update(D3_SNO_DIR=str(Path(overlay).resolve()), D3_SAVE_DIR=str(Path(save).resolve()),
               D3_ASSET_STUDIO="1")
    if world:
        env["D3_LOAD_WORLD"] = world
    if hero:
        env["D3_CLASS"] = hero
    env.update(extra or {})
    return env


def launch(game, overlay, save=None, world=None, hero=None, extra=None,
           commands=None, log=None):
    """Starts the build on the overlay with a new save; returns (process, save folder).

    `world` defaults to the plan's (the new monster's zone), else town."""
    game = Path(game)
    if not game.is_file():
        raise ValueError(f"no game build at {game}")
    save = Path(save) if save else new_save()
    lines = prepare(overlay, save, commands)
    world = world or plan(overlay).get("world") or "trOUT_Town"
    hero = hero or plan(overlay).get("hero") or "monk"     # a Skill project's plan names its class
    out = open(log, "w") if log else subprocess.DEVNULL
    proc = subprocess.Popen([str(game)], cwd=str(game.parent), stdout=out, stderr=subprocess.STDOUT,
                            env=environment(overlay, save, world, hero, extra))
    # The thread that sends the commands once in game; whoever started the test may join it
    # (a script that would otherwise end, and take the thread with it).
    proc.studio_sender = send_when_in_game(proc, save, lines) if lines else None
    return proc, save


def send(save, *commands):
    """More cheats commands for a running test (the game takes the file twice a second)."""
    path = Path(save) / "cheats" / "commands.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(50):
        if not path.exists():
            break
        time.sleep(.1)
    with path.open("a") as stream:
        stream.write("".join(c + "\n" for c in commands))
