"""Small authored contract shared by the Blender panel and native packer."""
from dataclasses import dataclass
import math
import re


@dataclass(frozen=True)
class ActorProject:
    name: str = "BellWarden"
    base: int = 910307
    damage: float = 0.12
    radius: float = 2.6
    reach: float = 9.0
    cooldown: float = 2.0

    def __post_init__(self):
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,31}", self.name):
            raise ValueError("Asset name: use 1–32 letters, digits or underscores, starting with a letter")
        if type(self.base) is not int or not 900000 <= self.base <= 999994:
            raise ValueError("First asset ID: use 900000–999994; six consecutive IDs are reserved")
        for title,val,lo,hi in (("Damage fraction",self.damage,.01,.40),("Impact radius",self.radius,.25,15),
                                ("Start range",self.reach,1,30),("Recovery delay",self.cooldown,.25,20)):
            if not math.isfinite(val) or not lo <= val <= hi:
                raise ValueError(f"{title}: expected {lo:g}–{hi:g}")

    @property
    def stem(self):
        return "AssetStudio_" + self.name

    @property
    def entries(self):
        return tuple((g,self.base+i,self.stem+s) for i,(g,s) in enumerate(
            ((1,""),(9,"_Body"),(44,"_Atlas"),(6,"_Idle"),(6,"_Attack"),(8,"_AnimSet"))))

    def encounter(self):
        return (f"D3_ASSET_STUDIO_ENCOUNTER_V1\n{self.stem} {self.base} {self.base+4}\n"
                f"{self.damage:.6f} {self.radius:.6f} {self.reach:.6f} {self.cooldown:.6f}\n")


WARDEN = ActorProject()
