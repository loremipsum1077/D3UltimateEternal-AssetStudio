"""The studio's wizard framework: shelves, projects, steps, validation and writers.

Everything here is plain Python, so it runs and is tested without Blender or game data.
The Blender add-on (studio/blender_studio.py) draws any wizard from this model.

    project.py    a saved project: the user's own inputs and stock IDs, versioned JSON
    model.py      Field, Step, Wizard and the Runner that walks a project through them
    validate.py   checks every shelf shares: names, ID blocks, collisions, sizes, field values
    shelves.py    the eight shelves (Monster, Item, Look, ...) and their wizards
    gamedata.py   reading stock files from a library, writing new ones with sno_json
    overlay.py    a private overlay folder for D3_SNO_DIR, PS4 or Switch build
    writer.py     the interface each shelf's writer implements
    monster.py    the Monster wizard and its writer
    launch.py     one private test run: overlay, throwaway save, cheats commands
"""
