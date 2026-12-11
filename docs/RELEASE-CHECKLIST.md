# 1.0 release checklist

What is ready, and the decisions that are the owner's. Nothing here has been done yet.

## Ready

- [x] Roadmap phases 1 to 5 ticked, with what is left out of 1.0 written down
  ([ROADMAP.md](ROADMAP.md))
- [x] README "Getting started" for players (import a recipe) and creators (the wizards)
- [x] [TRYING-THE-WIZARDS.md](TRYING-THE-WIZARDS.md) followed from a clean clone with a fresh
  Blender profile and work folder, PS4 and Switch data
- [x] [RELEASE-NOTES-1.0.md](RELEASE-NOTES-1.0.md)
- [x] Version: `studio/version.py` and the add-on's `bl_info` say 1.0 (the studio says
  `1.0.0-rc.1` until the tag)
- [x] Leak guard over the whole tree, and a scan of the whole Git history for game data and
  private details (results in the phase 5 pull request)

## Decisions for the owner

1. **Make the repository public.** Phase 0's gate also asks for this. Before: read the history
   scan's results in the phase 5 pull request.
2. **Version.** Change `studio/version.py` from `1.0.0-rc.1` to `1.0.0` in the release commit.
3. **Tag** the release commit `v1.0.0` on `main`.
4. **Package the add-on** as a release asset:
   `python3 studio/build_blender_addon.py d3_studio-1.0.0.zip` (source only, no game data:
   it is `blender_studio.py` as the add-on's `__init__.py`), and attach it to the GitHub
   release with the release notes as its text.
5. **NSD3Recomp**: which release of NSD3Recomp the notes point at (the studio needs its Cheats
   and Loose Files mods and its zone builder, all on `dev` today).
6. **The outside tester** of phase 3's gate: release first, or wait for one.
