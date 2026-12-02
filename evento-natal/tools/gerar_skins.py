#!/usr/bin/env python3
"""Gera as skins natalinas (aspecto "natal") a partir dos modelos oficiais do Cobblemon.

Como funciona:
- Lê o resolver base de cada espécie (modelo, textura, shiny, camadas).
- Acha o "cubo principal" da cabeça e do corpo no modelo e prende os acessórios
  como OSSOS NOVOS filhos do osso dono desse cubo. Assim os acessórios seguem
  todas as animações do Pokémon (o poser/animações continuam os oficiais).
- Recolore a textura conforme o conceito (ramp de cores, listras, confeitos...),
  normal e shiny (shiny com paleta própria), e pinta os acessórios numa área nova
  da textura (a textura cresce; as UVs originais não mudam).
- Gera camada emissiva (brilho) para conceitos luminosos.

Modelos/texturas base: Cobblemon, licença CC BY-NC (uso não comercial, com crédito).

Uso: python gerar_skins.py <cobblemon.jar> <pasta_saida> [especie ...]
"""
import colorsys
import io
import json
import math
import random
import re
import sys
import zipfile
from pathlib import Path

from PIL import Image

# ======================================================================= cores
C = {
    "red": (200, 22, 46), "red_d": (140, 10, 28), "red_l": (232, 70, 84),
    "white": (246, 246, 246), "white_d": (208, 214, 226),
    "green": (32, 128, 64), "green_d": (18, 84, 40), "green_l": (70, 170, 90),
    "gold": (238, 190, 52), "gold_d": (176, 124, 22), "gold_l": (255, 232, 130),
    "black": (34, 32, 38), "black_l": (64, 60, 70),
    "brown": (110, 66, 32), "brown_d": (70, 40, 18), "brown_l": (150, 96, 52),
    "cyan": (150, 225, 255), "cyan_d": (70, 160, 220), "cyan_l": (225, 248, 255),
    "gray": (140, 142, 150), "gray_d": (90, 92, 100), "orange": (240, 130, 30),
    "orange_d": (190, 90, 20), "navy": (30, 40, 96), "pink": (240, 140, 180),
    "purple": (140, 70, 200), "blue": (60, 110, 230),
}
LIGHTS = [C["red"], C["gold_l"], C["green_l"], C["blue"], C["pink"]]


# ======================================================================= modelo
def cube_box(c):
    o, s = c["origin"], c["size"]
    lo = [min(o[i], o[i] + s[i]) for i in range(3)]
    hi = [max(o[i], o[i] + s[i]) for i in range(3)]
    return lo, hi


SKIP = re.compile(r"(ear|horn|hair|jaw|mouth|eye|tongue|teeth|tooth|lid|brow|cheek|tuft|crest|"
                  r"antenna|whisker|fin|tail|leg|arm|wing|hand|foot|feet|claw|locator|emote|"
                  r"shine|beak|nose|muzzle|snout|horn|flame|fire|leaf|petal|spike|tusk|fang|"
                  r"ribbon|feeler|bow|tuft|mane|fluff)", re.I)


class Model:
    def __init__(self, geo):
        self.geo = geo
        self.g = geo["minecraft:geometry"][0]
        self.bones = {b["name"]: b for b in self.g["bones"]}
        self.children = {}
        for b in self.g["bones"]:
            self.children.setdefault(b.get("parent"), []).append(b["name"])

    def subtree(self, name):
        out, st = [], [name]
        while st:
            n = st.pop()
            out.append(n)
            st += self.children.get(n, [])
        return out

    def cubes(self, names, skip=True):
        res = []
        for n in names:
            if skip and SKIP.search(n):
                continue
            for c in self.bones[n].get("cubes", []):
                lo, hi = cube_box(c)
                vol = (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2])
                if vol > 0:
                    res.append((vol, n, lo, hi))
        return sorted(res, key=lambda r: -r[0])

    def anchors(self):
        names = list(self.bones)
        head_bone = next((n for n in names if n.lower() == "head"), None) or \
            next((n for n in names if re.fullmatch(r"head\w*", n, re.I) and self.bones[n].get("cubes") is not None), None) or \
            next((n for n in names if "head" in n.lower()), None)
        head_set = set(self.subtree(head_bone)) if head_bone else set()
        head = (self.cubes(head_set) or self.cubes(head_set, skip=False)) if head_bone else []
        body = self.cubes([n for n in names if n not in head_set]) or \
            self.cubes([n for n in names if n not in head_set], skip=False)
        if not body:
            body = head
        if not head:
            head = body
        _, hb, hlo, hhi = head[0]
        _, bb, blo, bhi = body[0]
        return {"head": (hb, hlo, hhi), "body": (bb, blo, bhi)}


# ======================================================================= acessórios
# Cada cubo: origin/size em coordenadas do modelo + "paint" (como pintar) + "glow".
def cube(o, s, paint, inflate=0.0, glow=False, rot=None, pivot=None):
    c = {"origin": [round(v, 3) for v in o], "size": [int(round(v)) for v in s], "paint": paint}
    if inflate:
        c["inflate"] = inflate
    if glow:
        c["glow"] = True
    return c


def bone(name, parent, pivot, cubes, rot=None):
    b = {"name": name, "parent": parent, "pivot": [round(v, 3) for v in pivot], "cubes": cubes}
    if rot:
        b["rotation"] = rot
    return b


def hdims(a):
    bn, lo, hi = a
    w, h, d = hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]
    cx, cz = (lo[0] + hi[0]) / 2, (lo[2] + hi[2]) / 2
    return bn, lo, hi, w, h, d, cx, cz, max(w, d)


def acc_santa_hat(a, color="felt", tip_color=None, bell=False, tall=1.0, prefix="hat"):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    bw = max(4, round(S) + 1)
    t = [max(3, bw - 1), max(3, bw - 3), max(2, bw - 5)]
    hh = [max(2, round(S * 0.3 * tall)), max(2, round(S * 0.22 * tall)), max(2, round(S * 0.2 * tall))]
    y = hi[1] - 1
    cubes = [cube([cx - bw / 2, y, cz - bw / 2], [bw, 2, bw], "fur", 0.05)]
    yy, zoff = y + 2, 0
    for i in range(3):
        cubes.append(cube([cx - t[i] / 2, yy, cz + zoff - t[i] / 2], [t[i], hh[i], t[i]], color))
        yy += hh[i]
        zoff += 0.5
    tw = max(2, round(t[2] * 0.6))
    tl = max(3, round(S * 0.35 * tall))
    pz = cz + zoff
    tipc = [cube([cx - tw / 2, yy - 0.5, pz - tw / 2], [tw, tl, tw], tip_color or color)]
    pom = max(2, tw + 1)
    end = [cube([cx - pom / 2, yy - 0.5 + tl, pz - pom / 2], [pom, pom, pom],
                "gold" if bell else "fur", 0.2, glow=bell)]
    return [bone(f"natal_{prefix}", bn, [cx, y, cz], cubes),
            bone(f"natal_{prefix}_tip", f"natal_{prefix}", [cx, yy, pz + tw / 2], tipc, [-115, 0, 0]),
            bone(f"natal_{prefix}_end", f"natal_{prefix}_tip", [cx, yy + tl, pz], end)]


def acc_elf_hat(a):
    return acc_santa_hat(a, color="green_felt", tip_color="green_felt", bell=True, tall=1.5, prefix="elf")


def acc_beanie(a, color="stripes"):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    bw = max(4, round(S) + 1)
    b1 = max(3, bw - 2)
    y = hi[1] - 1
    hb = max(2, round(S * 0.25))
    hd = max(2, round(S * 0.2))
    pom = max(2, round(S * 0.25))
    return [bone("natal_beanie", bn, [cx, y, cz], [
        cube([cx - bw / 2, y, cz - bw / 2], [bw, hb, bw], color, 0.05),
        cube([cx - b1 / 2, y + hb, cz - b1 / 2], [b1, hd, b1], color),
        cube([cx - pom / 2, y + hb + hd, cz - pom / 2], [pom, pom, pom], "fur", 0.2)])]


def acc_top_hat(a):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    bw = max(5, round(S * 0.95) + 2)
    cw = max(3, round(S * 0.6))
    ch = max(3, round(S * 0.75))
    y = hi[1] - 0.5
    return [bone("natal_tophat", bn, [cx, y, cz], [
        cube([cx - bw / 2, y, cz - bw / 2], [bw, 1, bw], "black"),
        cube([cx - cw / 2, y + 1, cz - cw / 2], [cw, ch, cw], "black"),
        cube([cx - cw / 2, y + 1, cz - cw / 2], [cw, 1, cw], "red", 0.15)], [0, 0, -8])]


def acc_crown(a, paint="gold", gem=True):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    bw = max(5, round(S * 0.95))
    bh = max(2, round(S * 0.18))
    y = hi[1] - 0.5
    cubes = [cube([cx - bw / 2, y, cz - bw / 2], [bw, bh, bw], paint, glow=(paint == "crystal"))]
    sp = max(1, round(S * 0.15))
    for dx, dz in ((-1, -1), (1, -1), (-1, 1), (1, 1), (0, -1), (0, 1), (-1, 0), (1, 0)):
        px = cx + dx * (bw / 2 - sp / 2) - sp / 2
        pz = cz + dz * (bw / 2 - sp / 2) - sp / 2
        cubes.append(cube([px, y + bh, pz], [sp, sp + 1, sp], paint, glow=(paint == "crystal")))
    if gem:
        cubes.append(cube([cx - 0.5, y + 0.2, cz - bw / 2 - 0.3], [1, 1, 1], "red_glow", glow=True))
    return [bone("natal_crown", bn, [cx, y, cz], cubes)]


def acc_tiara(a):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    bw = max(4, round(w * 0.8))
    y = hi[1] - 1
    z = lo[2] + 0.5
    cubes = [cube([cx - bw / 2, y, z - 0.5], [bw, 1, 1], "crystal", glow=True)]
    for i, hgt in enumerate((2, 3, 4, 3, 2)):
        x = cx - 2.5 + i
        cubes.append(cube([x, y + 1, z - 0.5], [1, max(1, round(hgt * S / 10)), 1], "crystal", glow=True))
    return [bone("natal_tiara", bn, [cx, y, z], cubes)]


def acc_shako(a):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    b = max(3, round(S * 0.7))
    hh = max(4, round(S * 0.9))
    y = hi[1] - 0.5
    return [bone("natal_shako", bn, [cx, y, cz], [
        cube([cx - b / 2, y, cz - b / 2], [b, hh, b], "red"),
        cube([cx - b / 2, y + hh - 1, cz - b / 2], [b, 1, b], "black", 0.1),
        cube([cx - 1, y + hh * 0.45, cz - b / 2 - 0.3], [2, 2, 1], "gold"),
        cube([cx - b / 2, y, cz - b / 2 - 2], [b, 1, 2], "black"),
        cube([cx - 0.5, y + hh, cz - 0.5], [1, 2, 1], "white", 0.2)])]


def acc_halo(a):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    r = max(3, round(S * 0.7))
    y = hi[1] + max(2, S * 0.35)
    cubes = [cube([cx - r / 2, y, cz - r / 2], [r, 1, 1], "gold", glow=True),
             cube([cx - r / 2, y, cz + r / 2 - 1], [r, 1, 1], "gold", glow=True),
             cube([cx - r / 2, y, cz - r / 2 + 1], [1, 1, r - 2], "gold", glow=True),
             cube([cx + r / 2 - 1, y, cz - r / 2 + 1], [1, 1, r - 2], "gold", glow=True)]
    return [bone("natal_halo", bn, [cx, y, cz], cubes)]


def acc_star(a):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    s = max(3, round(S * 0.55))
    if s % 2 == 0:
        s += 1
    y = hi[1] + 0.5
    return [bone("natal_star", bn, [cx, y, cz], [
        cube([cx - s / 2, y + s / 2 - 0.5, cz - 0.5], [s, 1, 1], "gold", glow=True),
        cube([cx - 0.5, y, cz - 0.5], [1, s, 1], "gold", glow=True)]),
        bone("natal_star_x", "natal_star", [cx, y + s / 2, cz], [
            cube([cx - s / 2 + 1, y + s / 2 - 0.5, cz - 0.5], [s - 2, 1, 1], "gold", glow=True),
            cube([cx - 0.5, y + 1, cz - 0.5], [1, s - 2, 1], "gold", glow=True)], [0, 0, 45])]


def acc_antlers(a):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    L = max(3, round(S * 0.6))
    out = []
    for side, sx in (("r", -1), ("l", 1)):
        x = cx + sx * w * 0.32
        y = hi[1] - 0.5
        out.append(bone(f"natal_antler_{side}", bn, [x, y, cz], [
            cube([x - 0.5, y, cz - 0.5], [1, L, 1], "brown"),
            cube([x - 0.5 + sx * 0.5, y + L * 0.4, cz - 0.5], [1, max(2, L // 2), 1], "brown")],
            [0, 0, -sx * 22]))
        out.append(bone(f"natal_antler_{side}2", f"natal_antler_{side}", [x, y + L - 1, cz], [
            cube([x - 0.5, y + L - 1, cz - 0.5], [1, max(2, L // 2), 1], "brown")], [0, 0, -sx * 30]))
    return out


def acc_horns(a):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    L = max(2, round(S * 0.3))
    out = []
    for side, sx in (("r", -1), ("l", 1)):
        x = cx + sx * w * 0.35
        y = hi[1] - 0.5
        out.append(bone(f"natal_horn_{side}", bn, [x, y, cz], [
            cube([x - 1, y, cz - 1], [2, L, 2], "black")], [-25, 0, -sx * 25]))
        out.append(bone(f"natal_horn_{side}2", f"natal_horn_{side}", [x, y + L, cz], [
            cube([x - 0.5, y + L, cz - 0.5], [1, L, 1], "black_l")], [-40, 0, -sx * 10]))
    return out


def acc_nose(a, paint="red_glow", glow=True, length=1):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    s = max(1, round(S * 0.18))
    y = lo[1] + h * 0.35
    return [bone("natal_nose", bn, [cx, y, lo[2]], [
        cube([cx - s / 2, y - s / 2, lo[2] - length * s], [s, s, length * s], paint, 0.1, glow=glow)])]


def acc_flame(a):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    s = max(2, round(S * 0.3))
    y = hi[1] - 0.5
    return [bone("natal_wick", bn, [cx, y, cz], [
        cube([cx - 0.5, y, cz - 0.5], [1, 1, 1], "black"),
        cube([cx - s / 2, y + 1, cz - s / 2], [s, s + 1, s], "flame", glow=True),
        cube([cx - 0.5, y + s + 2, cz - 0.5], [1, max(1, s // 2), 1], "flame_tip", glow=True)])]


def acc_beard(a):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    bw = max(3, round(w * 0.8))
    bh = max(2, round(h * 0.45))
    return [bone("natal_beard", bn, [cx, lo[1], lo[2]], [
        cube([cx - bw / 2, lo[1] - bh * 0.6, lo[2] - 1.2], [bw, bh, 2], "fur", 0.1),
        cube([cx - bw / 4, lo[1] - bh * 0.6 - 2, lo[2] - 1.2], [max(2, bw // 2), 2, 2], "fur")])]


def acc_bow(a, paint="red"):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    s = max(2, round(S * 0.3))
    y = hi[1] - 0.3
    return [bone("natal_bow", bn, [cx, y, cz], [
        cube([cx - 1, y, cz - 1], [2, 2, 2], paint, 0.1)]),
        bone("natal_bow_l", "natal_bow", [cx + 1, y + 1, cz], [
            cube([cx + 1, y + 0.5, cz - 1], [s, s, 2], paint)], [0, 0, 25]),
        bone("natal_bow_r", "natal_bow", [cx - 1, y + 1, cz], [
            cube([cx - 1 - s, y + 0.5, cz - 1], [s, s, 2], paint)], [0, 0, -25])]


def acc_holly(a):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    y = hi[1] - 0.3
    return [bone("natal_holly", bn, [cx, y, cz], [
        cube([cx - 3, y, cz - 1], [3, 1, 2], "green_felt"),
        cube([cx, y, cz - 1], [3, 1, 2], "green_felt"),
        cube([cx - 1, y + 0.5, cz - 1.5], [1, 1, 1], "red_glow", 0.1),
        cube([cx, y + 0.5, cz - 0.5], [1, 1, 1], "red_glow", 0.1)], [0, 20, 0])]


def acc_gold_cap(a):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    s = max(3, round(S * 0.35))
    y = hi[1] - 0.5
    return [bone("natal_cap", bn, [cx, y, cz], [
        cube([cx - s / 2, y, cz - s / 2], [s, 2, s], "gold", 0.1),
        cube([cx - 1.5, y + 2, cz - 0.5], [3, 2, 1], "gold")])]


def acc_earmuffs(a):
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    s = max(2, round(S * 0.3))
    y = lo[1] + h * 0.5
    return [bone("natal_earmuffs", bn, [cx, y, cz], [
        cube([lo[0] - 1.5, y - s / 2, cz - s / 2], [2, s, s], "pink_fur", 0.1),
        cube([hi[0] - 0.5, y - s / 2, cz - s / 2], [2, s, s], "pink_fur", 0.1),
        cube([lo[0] - 0.5, hi[1], cz - 0.5], [round(w) + 1, 1, 1], "gray")])]


def acc_scarf(a, paint="stripes", bells=False):
    """Cachecol em volta da base da cabeça: segue cabeça e pescoço nas animações."""
    bn, lo, hi, w, h, d, cx, cz, S = hdims(a)
    sw, sd = round(w) + 1, round(d) + 1
    y = lo[1] - 0.5
    cubes = [cube([cx - sw / 2, y, cz - sd / 2], [sw, 2, sd], paint, 0.2)]
    if bells:
        for i in (-1, 0, 1):
            cubes.append(cube([cx + i * 2 - 0.5, y - 1.2, lo[2] - 1], [1, 1, 1], "gold", 0.15, glow=True))
    tail = [cube([cx + sw / 4 - 1, y - 3, lo[2] - 1], [2, 4, 1], "tail" if paint == "stripes" else paint)]
    return [bone("natal_scarf", bn, [cx, y, cz], cubes),
            bone("natal_scarf_tail", "natal_scarf", [cx + sw / 4, y + 1, lo[2] - 0.5], tail, [10, 0, -8])]


# ---- acessórios de corpo
def bdims(a):
    return hdims(a)


def acc_cape(a, paint="red"):
    bn, lo, hi, w, h, d, cx, cz, S = bdims(a)
    cw = max(4, round(w) + 2)
    ch = max(4, round(h * 1.1))
    y = hi[1]
    z = hi[2] + 0.3
    return [bone("natal_cape", bn, [cx, y, z], [
        cube([cx - cw / 2, y - ch, z], [cw, ch, 1], paint),
        cube([cx - cw / 2, y - ch, z], [cw, 1, 1], "fur", 0.1),
        cube([cx - cw / 2, y - 1, z], [cw, 1, 1], "gold", 0.1)], [8, 0, 0])]


def acc_backpack(a):
    bn, lo, hi, w, h, d, cx, cz, S = bdims(a)
    bw = max(3, round(w * 0.6))
    bh = max(3, round(h * 0.6))
    y = lo[1] + h * 0.3
    return [bone("natal_backpack", bn, [cx, y, hi[2]], [
        cube([cx - bw / 2, y, hi[2]], [bw, bh, 3], "brown"),
        cube([cx - bw / 2, y + bh - 1, hi[2] + 3], [bw, 1, 1], "red"),
        cube([cx - bw / 2 - 0.5, y - 1, hi[2] + 0.5], [bw + 1, 1, 2], "red", 0.1)])]


def acc_lights(a):
    bn, lo, hi, w, h, d, cx, cz, S = bdims(a)
    y = lo[1] + h * 0.55
    cubes = []
    n = max(6, int((w + d) / 2))
    for i in range(n):
        ang = 2 * math.pi * i / n
        x = cx + math.cos(ang) * (w / 2 + 0.3)
        z = cz + math.sin(ang) * (d / 2 + 0.3)
        cubes.append(cube([x - 0.5, y + (i % 2) * 0.6, z - 0.5], [1, 1, 1], f"light{i % 5}", 0.1, glow=True))
    cubes.append(cube([lo[0] - 0.2, y + 0.3, lo[2] - 0.2], [round(w) + 1, 0, 0] if False else [1, 1, 1], "green_felt"))
    return [bone("natal_lights", bn, [cx, y, cz], cubes)]


def acc_chains(a):
    bn, lo, hi, w, h, d, cx, cz, S = bdims(a)
    y = lo[1] + h * 0.5
    sw, sd = round(w) + 1, round(d) + 1
    return [bone("natal_chains", bn, [cx, y, cz], [
        cube([cx - sw / 2, y, cz - sd / 2], [sw, 1, sd], "chain", 0.2),
        cube([cx - 1, y - 2, lo[2] - 1], [2, 2, 1], "chain", 0.1)], [0, 0, 12])]


def acc_ribbon(a):
    bn, lo, hi, w, h, d, cx, cz, S = bdims(a)
    sw, sh, sd = round(w) + 1, round(h) + 1, round(d) + 1
    return [bone("natal_ribbon", bn, [cx, lo[1], cz], [
        cube([cx - 1, lo[1] - 0.5, cz - sd / 2], [2, sh, sd], "gold", 0.15),
        cube([cx - sw / 2, lo[1] - 0.5, cz - 1], [sw, sh, 2], "gold", 0.15)])]


def acc_clock(a):
    bn, lo, hi, w, h, d, cx, cz, S = bdims(a)
    s = max(3, round(min(w, h) * 0.45))
    y = lo[1] + h * 0.45
    return [bone("natal_clock", bn, [cx, y, lo[2]], [
        cube([cx - s / 2, y - s / 2, lo[2] - 1], [s, s, 1], "clock", 0.05, glow=True)])]


def acc_wings(a):
    bn, lo, hi, w, h, d, cx, cz, S = bdims(a)
    ww = max(4, round(w * 0.9))
    wh = max(4, round(h * 0.9))
    y = lo[1] + h * 0.5
    z = hi[2] + 0.2
    return [bone("natal_wing_l", bn, [cx + 0.5, y, z], [
        cube([cx + 0.5, y - wh / 3, z], [ww, wh, 1], "fur")], [0, -25, 15]),
        bone("natal_wing_r", bn, [cx - 0.5, y, z], [
            cube([cx - 0.5 - ww, y - wh / 3, z], [ww, wh, 1], "fur")], [0, 25, -15])]


def acc_ice_spikes(a):
    bn, lo, hi, w, h, d, cx, cz, S = bdims(a)
    cubes = []
    rng = random.Random(int(w * 100 + h))
    for i in range(5):
        x = lo[0] + w * (0.15 + 0.7 * rng.random())
        z = lo[2] + d * (0.2 + 0.6 * rng.random())
        hh = max(2, round(S * (0.15 + 0.15 * rng.random())))
        cubes.append(cube([x - 0.5, hi[1] - 0.5, z - 0.5], [1, hh, 1], "crystal", 0.1, glow=True))
    return [bone("natal_icespikes", bn, [cx, hi[1], cz], cubes)]


HEAD_ACC = {"santa_hat": acc_santa_hat, "elf_hat": acc_elf_hat, "beanie": acc_beanie,
            "beanie_red": lambda a: acc_beanie(a, "felt"), "top_hat": acc_top_hat,
            "crown": acc_crown, "ice_crown": lambda a: acc_crown(a, "crystal", gem=False),
            "tiara": acc_tiara, "shako": acc_shako, "halo": acc_halo, "star": acc_star,
            "antlers": acc_antlers, "horns": acc_horns, "red_nose": acc_nose,
            "carrot": lambda a: acc_nose(a, "orange", False, 3), "beard": acc_beard, "flame": acc_flame,
            "bow": acc_bow, "bow_gold": lambda a: acc_bow(a, "gold"), "holly": acc_holly,
            "gold_cap": acc_gold_cap, "earmuffs": acc_earmuffs, "scarf": acc_scarf,
            "scarf_red": lambda a: acc_scarf(a, "felt"), "scarf_white": lambda a: acc_scarf(a, "fur"),
            "bells": lambda a: acc_scarf(a, "felt", bells=True),
            "bells_green": lambda a: acc_scarf(a, "green_felt", bells=True)}
BODY_ACC = {"cape": acc_cape, "backpack": acc_backpack, "lights": acc_lights, "chains": acc_chains,
            "ribbon": acc_ribbon, "clock": acc_clock, "wings": acc_wings, "ice_spikes": acc_ice_spikes}


# ======================================================================= pintura
def faces(u, v, w, h, d):
    return {"up": (u + d, v, w, d), "down": (u + d + w, v, w, d),
            "east": (u, v + d, d, h), "north": (u + d, v + d, w, h),
            "west": (u + d + w, v + d, d, h), "south": (u + 2 * d + w, v + d, w, h)}


SHADE = {"up": 1.08, "down": 0.72, "north": 1.0, "south": 0.9, "east": 0.85, "west": 0.85}


def mul(c, k):
    return tuple(max(0, min(255, int(ch * k))) for ch in c)


def hls(c):
    return colorsys.rgb_to_hls(*(v / 255 for v in c))


def from_hls(h, l, s):
    r, g, b = colorsys.hls_to_rgb(h % 1, max(0, min(1, l)), max(0, min(1, s)))
    return (int(r * 255), int(g * 255), int(b * 255))


def shiny_family(stops):
    """Decide UMA regra shiny para a paleta inteira (pela cor do meio), para não misturar mapeamentos."""
    mid = stops[len(stops) // 2]
    h, l, s = hls(mid)
    hd = h * 360
    if s < 0.15:
        return "white" if l > 0.45 else "dark"
    if 12 <= hd < 48 and l < 0.5 and s < 0.8:
        return "brown"
    if hd < 15 or hd >= 335:
        return "red"
    if hd < 70:
        return "gold"
    if hd < 170:
        return "green"
    if hd < 255:
        return "blue"
    return "purple"


def shiny_color(c, fam=None):
    """Paleta shiny: 'Natal invertido'. Vermelho<->verde, dourado->prata, azul/branco->dourado,
    chocolate->chocolate branco, roxo/rosa->menta gelada. Mantém a luminosidade (leitura da forma)."""
    h, l, s = hls(c)
    hd = h * 360
    if fam == "white":
        return from_hls(42 / 360, l, 0.45)
    if fam == "dark":
        return from_hls(222 / 360, l, 0.35)
    if fam == "brown":
        return from_hls(36 / 360, min(0.94, l + 0.3), 0.42)
    if fam == "red":
        return from_hls(140 / 360, l, s * 0.85)
    if fam == "gold":
        return from_hls(212 / 360, l, s * 0.28)
    if fam == "green":
        return from_hls(354 / 360, l, s)
    if fam == "blue":
        return from_hls((26 + 20 * l) / 360, l, max(s, 0.62) + (0.12 if l < 0.4 else 0))
    if fam == "purple":
        return from_hls(170 / 360, l, s * 0.7)
    if s < 0.15:                                   # branco/cinza
        return from_hls(42 / 360, l, 0.45) if l > 0.45 else from_hls(222 / 360, l, 0.35)
    if 15 <= hd < 55 and l < 0.38:                 # marrom / chocolate / gengibre
        return from_hls(36 / 360, min(0.92, l + 0.32), 0.42)
    if hd < 15 or hd >= 335:                       # vermelho -> verde pinheiro
        return from_hls(140 / 360, l, s * 0.85)
    if hd < 70:                                    # dourado / laranja / amarelo -> prata gelada
        return from_hls(212 / 360, l, s * 0.28)
    if hd < 170:                                   # verde -> vermelho
        return from_hls(354 / 360, l, s)
    if hd < 255:                                   # azul / ciano -> dourado
        return from_hls((26 + 20 * l) / 360, l, max(s, 0.62) + (0.12 if l < 0.4 else 0))
    return from_hls(170 / 360, l, s * 0.7)         # roxo / rosa -> menta gelada


def shade_fn(base, dark, light=None, p=0.07, seed=0):
    """Tinta de acessório com sombreamento estruturado (luz em cima, sombra embaixo)
    e textura leve determinística, em vez de ruído aleatório."""
    light = light or mul(base, 1.14)

    def fn(f, x, y, fw, fh):
        if f == "up":
            return light
        if f == "down":
            return dark
        if fh >= 3 and y == 0:
            return light
        if fh >= 3 and y == fh - 1:
            return dark
        if ((x * 7 + y * 13 + seed) % 97) / 97 < p:
            return dark
        return base
    return fn


def painter(kind, rng, shiny):
    red, red_d = C["red"], C["red_d"]
    grn, grn_d = C["green"], C["green_d"]
    if shiny:                       # shiny: paleta natalina invertida
        red, red_d, grn, grn_d = C["green"], C["green_d"], C["red"], C["red_d"]
    k = {
        "fur": shade_fn(C["white"], (196, 206, 222), (255, 255, 255)),
        "pink_fur": shade_fn(C["pink"], (205, 110, 150)),
        "felt": shade_fn(red, red_d),
        "red": shade_fn(red, red_d),
        "red_glow": shade_fn((235, 30, 40), (170, 15, 25), (255, 110, 110), p=0),
        "green_felt": shade_fn(grn, grn_d),
        "gold": shade_fn(C["gold"], C["gold_d"], C["gold_l"]),
        "black": shade_fn(C["black"], (18, 16, 20), C["black_l"]),
        "black_l": shade_fn(C["black_l"], C["black"]),
        "brown": shade_fn(C["brown"], C["brown_d"], C["brown_l"], p=0.2),
        "orange": shade_fn(C["orange"], C["orange_d"], (255, 170, 70)),
        "gray": shade_fn(C["gray"], C["gray_d"]),
        "flame": lambda f, x, y, fw, fh: (255, 236, 120) if y < fh / 2 else (255, 150, 40),
        "flame_tip": lambda f, x, y, fw, fh: (255, 250, 200),
        "chain": lambda f, x, y, fw, fh: C["gray"] if (x + y) % 2 == 0 else C["gray_d"],
        "crystal": shade_fn(C["cyan"], C["cyan_d"], C["cyan_l"], p=0),
        "white": shade_fn(C["white"], C["white_d"], (255, 255, 255), p=0),
        "stripes": lambda f, x, y, fw, fh: (red if (x // 2) % 2 == 0 else grn) if f not in ("up", "down") else red,
        "tail": lambda f, x, y, fw, fh: C["white"] if y == fh - 1 else (red if (y // 2) % 2 == 0 else grn),
        "clock": lambda f, x, y, fw, fh: C["black"] if (f == "north" and (x == fw // 2 and y <= fh // 2 or y == fh // 2 and x >= fw // 2)) else C["gold_l"] if f == "north" else C["gold"],
    }
    if kind.startswith("light"):
        col = LIGHTS[int(kind[5:])]
        return lambda f, x, y, fw, fh: col
    return k[kind]


def paint_box(img, uv, size, fn):
    w, h, d = (abs(int(round(s))) for s in size)
    for face, (x0, y0, fw, fh) in faces(uv[0], uv[1], w, h, d).items():
        for y in range(fh):
            for x in range(fw):
                c = mul(fn(face, x, y, fw, fh), SHADE[face])
                img.putpixel((x0 + x, y0 + y), (*c, 255))


# ======================================================================= recolor
def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def ramp(stops, t):
    t = max(0.0, min(1.0, t))
    if t >= 1:
        return stops[-1]
    seg = t * (len(stops) - 1)
    i = int(seg)
    return lerp(stops[i], stops[i + 1], seg - i)


def recolor(img, region_h, spec, rng, shiny):
    """Recolore a área original (0..region_h) conforme o conceito. Retorna camada de brilho.

    Regras de qualidade:
    - traços escuros (olhos, boca, contorno) continuam escuros: o rosto nunca some;
    - brilhos dos olhos (branco puro) são preservados;
    - um pouco da cor original é mantida (keep) para não apagar marcas da espécie;
    - 'split' decide o lado pela luminosidade suavizada (sem manchas de camuflagem);
    - confeitos em grade espaçada (sem pontos colados virando ruído);
    - shiny usa paleta natalina invertida (shiny_color), não deslocamento de matiz.
    """
    if not spec:
        return None
    W = img.size[0]
    px = img.load()
    pal = spec.get("stops") or (spec.get("dark", []) + spec.get("light", [])) or spec.get("colors") or [(128, 128, 128)]
    fam = shiny_family(pal)
    sh = (lambda c: shiny_color(c, fam)) if shiny else (lambda c: c)
    if shiny and "shiny_stops" in spec:
        spec = dict(spec, type="ramp", stops=spec["shiny_stops"])
        sh = lambda c: c
    keep = spec.get("keep", 0.18)
    Lmap = {}
    for y in range(region_h):
        for x in range(W):
            r, g, b, a = px[x, y]
            if a > 0:
                Lmap[(x, y)] = (0.299 * r + 0.587 * g + 0.114 * b) / 255
    if not Lmap:
        return None
    lums = sorted(Lmap.values())
    lo_l, hi_l = lums[len(lums) // 50], lums[-len(lums) // 50 - 1]
    span = max(0.15, hi_l - lo_l)

    def smooth(x, y):
        vals = [Lmap[(x + dx, y + dy)] for dx in (-1, 0, 1) for dy in (-1, 0, 1) if (x + dx, y + dy) in Lmap]
        return sum(vals) / len(vals)

    glow = Image.new("RGBA", img.size, (0, 0, 0, 0)) if spec.get("glow") else None
    gpx = glow.load() if glow else None
    kind = spec["type"]
    for (x, y), L in Lmap.items():
        r, g, b, a = px[x, y]
        h_, l_, s_ = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        if s_ < 0.18 and L > 0.93:          # brilho do olho / dentes
            continue
        t = (L - lo_l) / span
        if kind == "ramp":
            stops = [sh(s) for s in spec["stops"]]
            c = ramp(stops, t)
        elif kind == "split":
            at = spec.get("at", 0.5)
            ts = (smooth(x, y) - lo_l) / span
            if ts < at:
                stops = [shiny_color(s, shiny_family(spec["dark"])) if shiny else s for s in spec["dark"]]
                c = ramp(stops, t / at)
            else:
                stops = [shiny_color(s, shiny_family(spec["light"])) if shiny else s for s in spec["light"]]
                c = ramp(stops, (t - at) / (1 - at))
        elif kind in ("stripes", "plaid"):
            w = spec.get("width", 3)
            if kind == "plaid":
                band = 1 if ((x // w) % 3 == 0 or (y // w) % 3 == 0) else 0
            elif spec.get("dir") == "h":
                band = (y // w) % 2
            else:
                band = ((x + y) // w) % 2
            cols = spec["colors"]
            if shiny:
                cols = [shiny_color(c0) if hls(c0)[2] > 0.15 else c0 for c0 in cols]
            stops = [mul(cols[band], 0.6), cols[band]]
            c = mul(cols[band], 0.72 + 0.38 * t)
        elif kind == "aurora":
            hue = (x / W * 0.6 + y / region_h * 0.4)
            stops = [sh(s) for s in spec["stops"]]
            c = mul(ramp(stops, hue % 1.0), 0.55 + 0.6 * t)
        else:
            continue
        # traços escuros (olhos, boca, contorno) continuam escuros
        if L < 0.26:
            c = lerp(mul(stops[0], 0.3), c, max(0.0, L / 0.26) * 0.5)
        elif keep:
            c = lerp(c, (r, g, b), keep) if s_ > 0.25 else c
        if x % 2 == 0 and y % 2 == 0 and L >= 0.2:
            for col, prob in spec.get("dots", []):
                if rng.random() < prob * 3:
                    c = col
                    break
        if spec.get("bark") and x % 3 == 0 and rng.random() < 0.6:
            c = mul(c, 0.72)
        if spec.get("cracks") and ((x * 7 + y * 3) % 23 == 0 or (x * 5 - y * 2) % 29 == 0):
            c = (225, 245, 255)
        px[x, y] = (*c, a)
        if gpx is not None and L >= 0.2 and (t > spec.get("glow_at", 0.82) or rng.random() < spec.get("sparkle", 0)):
            gpx[x, y] = (*c, 255)
    return glow


# ======================================================================= conceitos (escolhidos por popularidade, sem lendários/míticos)
SNOW = [(150, 170, 200), (220, 232, 245), (255, 255, 255)]
CRYSTAL = [(40, 90, 170), (120, 195, 240), (230, 250, 255)]
GOLD = [(120, 78, 12), (215, 160, 40), (255, 238, 150)]
GINGER = [(95, 48, 20), (165, 95, 45), (210, 145, 80)]
CHOC = [(38, 18, 10), (92, 52, 26), (150, 96, 56)]

CONCEPTS = {
    # id: (Pokémon, conceito, paleta, acessórios cabeça, acessórios corpo)
    "pikachu": ("Natal Clássico", None, ["santa_hat", "scarf"], []),
    "delibird": ("Papai Noel", None, ["santa_hat", "beard"], []),
    "eevee": ("Duende Natalino", None, ["elf_hat", "bells_green"], []),
    "arcanine": ("Rena de Natal", None, ["antlers", "red_nose", "bells"], []),
    "snorlax": ("Boneco de Neve", {"type": "ramp", "stops": SNOW}, ["top_hat", "carrot", "scarf"], []),
    "gardevoir": ("Anjo de Natal", {"type": "ramp", "stops": [(150, 150, 170), (245, 245, 250), (255, 236, 160)], "shiny_stops": [(196, 150, 70), (240, 206, 120), (255, 248, 215)], "glow": True, "glow_at": 0.95}, ["halo"], ["wings"]),
    "lucario": ("Soldadinho de Chumbo", {"type": "split", "dark": [(16, 22, 60), (40, 55, 120)], "light": [(170, 20, 35), (235, 70, 70)], "dots": [((240, 200, 60), 0.02)]}, ["shako"], []),
    "charizard": ("Rei do Natal", None, ["crown"], ["cape"]),
    "froslass": ("Rainha do Gelo", {"type": "ramp", "stops": CRYSTAL, "glow": True, "glow_at": 0.9}, ["tiara"], []),
    "gengar": ("Biscoito de Gengibre", {"type": "ramp", "stops": GINGER, "dots": [((255, 255, 255), 0.04)]}, ["bow"], []),
    "bulbasaur": ("Árvore de Natal", {"shiny_stops": [(40, 80, 110), (150, 200, 220), (250, 255, 255)], "type": "ramp", "stops": [(12, 55, 28), (34, 118, 54), (95, 180, 92)], "dots": [((230, 40, 50), 0.03), ((250, 210, 60), 0.03), ((70, 120, 240), 0.02)], "glow": True, "glow_at": 2, "sparkle": 0.03}, ["star"], []),
    "altaria": ("Espírito da Nevasca", {"type": "ramp", "stops": SNOW, "glow": True, "sparkle": 0.04, "glow_at": 2}, ["scarf_white"], []),
    "glaceon": ("Cristal de Gelo", {"type": "ramp", "stops": CRYSTAL, "glow": True, "glow_at": 0.88, "sparkle": 0.03}, ["ice_crown"], []),
    "tyranitar": ("Glaciar Ancestral", {"type": "ramp", "stops": [(18, 45, 88), (70, 130, 182), (172, 215, 240)], "cracks": True, "glow": True, "glow_at": 0.93}, [], ["ice_spikes"]),
    "vulpix": ("Raposa Ártica", {"type": "split", "at": 0.35, "dark": [(60, 100, 170), (120, 170, 230)], "light": [(220, 230, 245), (255, 255, 255)]}, ["scarf"], []),
    "piplup": ("Pinguim Polar", None, ["beanie", "scarf_red"], []),
    "riolu": ("Alpinista Natalino", None, ["beanie_red"], ["backpack"]),
    "lapras": ("Tempestade de Neve", {"type": "ramp", "stops": SNOW, "glow": True, "sparkle": 0.05, "glow_at": 2}, ["scarf"], []),
    "gyarados": ("Lago Congelado", {"type": "ramp", "stops": [(10, 38, 90), (40, 110, 180), (150, 210, 245)], "cracks": True}, [], []),
    "umbreon": ("Aurora Boreal", {"type": "aurora", "stops": [(40, 220, 140), (60, 160, 230), (170, 90, 230), (40, 220, 140)], "glow": True, "glow_at": 0.75}, [], []),
    "empoleon": ("Rei do Inverno", {"type": "ramp", "stops": CRYSTAL}, ["ice_crown"], ["cape"]),
    "mimikyu": ("Caixa de Presente", {"type": "ramp", "stops": [(110, 8, 20), (200, 25, 45), (245, 110, 120)]}, ["bow_gold"], ["ribbon"]),
    "ditto": ("Presente Surpresa", {"type": "ramp", "stops": [(15, 75, 40), (35, 140, 70), (120, 210, 130)], "keep": 0}, ["bow_gold"], ["ribbon"]),
    "sylveon": ("Guirlanda Viva", {"type": "ramp", "stops": [(16, 70, 36), (40, 135, 62), (120, 200, 110)], "dots": [((225, 30, 45), 0.05), ((255, 255, 255), 0.01)]}, ["holly"], []),
    "voltorb": ("Bola de Natal", {"type": "ramp", "stops": [(110, 0, 18), (205, 22, 44), (255, 140, 150)]}, ["gold_cap"], []),
    "starmie": ("Estrela da Árvore", {"type": "ramp", "stops": GOLD, "glow": True, "glow_at": 0.8}, [], []),
    "ampharos": ("Pisca-Pisca", None, ["scarf"], ["lights"]),
    "furret": ("Meia Natalina", {"type": "split", "at": 0.55, "dark": [(120, 10, 25), (200, 25, 45)], "light": [(235, 235, 240), (255, 255, 255)]}, ["scarf_white"], []),
    "dragonair": ("Bengala Doce", {"type": "stripes", "keep": 0, "colors": [(215, 25, 40), (250, 250, 250)], "width": 4}, ["bow"], []),
    "chimecho": ("Sino Natalino", {"type": "ramp", "stops": GOLD, "glow": True, "glow_at": 0.92}, ["bow"], []),
    "jigglypuff": ("Ornamento de Cristal", {"type": "ramp", "stops": [(70, 40, 160), (130, 170, 245), (240, 250, 255)], "glow": True, "glow_at": 0.9, "sparkle": 0.03}, ["gold_cap"], []),
    "teddiursa": ("Chocolatier", {"type": "ramp", "stops": CHOC, "dots": [((240, 60, 80), 0.02), ((80, 200, 240), 0.02), ((250, 230, 90), 0.02), ((255, 255, 255), 0.02)]}, ["scarf_red"], []),
    "bidoof": ("Gengibre Real", {"type": "ramp", "stops": GINGER, "dots": [((255, 255, 255), 0.05)]}, ["crown"], []),
    "psyduck": ("Pudim de Natal", {"type": "ramp", "stops": [(45, 22, 12), (100, 55, 28), (160, 100, 60)], "dots": [((120, 20, 30), 0.04)]}, ["holly"], []),
    "togepi": ("Bolo de Natal", {"type": "ramp", "stops": [(200, 150, 110), (240, 214, 180), (255, 248, 235)], "dots": [((210, 30, 45), 0.03), ((40, 140, 60), 0.03)]}, ["holly"], []),
    "clefairy": ("Marshmallow Quente", {"type": "ramp", "stops": [(190, 150, 140), (245, 228, 225), (255, 255, 255)], "keep": 0.3}, ["scarf_red"], []),
    "growlithe": ("Biscoito de Canela", {"type": "ramp", "stops": [(108, 54, 24), (176, 106, 56), (232, 172, 112)], "dots": [((255, 250, 240), 0.05)]}, ["scarf"], []),
    "spheal": ("Bala de Hortelã", {"type": "stripes", "keep": 0, "colors": [(215, 25, 40), (252, 252, 252)], "width": 3}, ["scarf"], []),
    "sinistea": ("Chá de Inverno", {"type": "ramp", "stops": [(50, 100, 70), (140, 190, 150), (225, 242, 225)], "glow": True, "glow_at": 0.95}, ["holly"], []),
    "sudowoodo": ("Rocambole Natalino", {"type": "ramp", "stops": [(48, 26, 14), (100, 60, 30), (165, 115, 72)], "bark": True, "dots": [((250, 250, 250), 0.03)]}, ["holly"], []),
    "goomy": ("Gelatina de Natal", {"type": "ramp", "stops": [(120, 8, 30), (215, 40, 60), (255, 150, 160)], "dots": [((60, 180, 80), 0.04), ((250, 220, 80), 0.03)]}, [], []),
    "togekiss": ("Guardião da Estrela", {"type": "ramp", "stops": [(170, 150, 110), (250, 245, 235), (255, 236, 150)], "glow": True, "glow_at": 0.96}, ["star"], []),
    "ninetales": ("Espírito do Natal", {"type": "ramp", "stops": [(120, 70, 30), (240, 215, 170), (255, 252, 240)], "dots": [((210, 30, 45), 0.02), ((40, 140, 60), 0.02)], "glow": True, "sparkle": 0.03, "glow_at": 2}, ["scarf_red"], []),
    "absol": ("Krampus", {"type": "split", "at": 0.5, "dark": [(25, 10, 12), (70, 20, 24)], "light": [(110, 30, 34), (170, 60, 50)]}, ["horns"], ["chains"]),
    "drifloon": ("Fantasma do Natal Passado", {"type": "ramp", "stops": [(70, 55, 40), (160, 140, 110), (236, 222, 190)]}, [], ["clock"]),
    "dusknoir": ("Fantasma do Natal Futuro", {"type": "ramp", "stops": [(5, 10, 30), (22, 42, 95), (75, 125, 205)], "glow": True, "glow_at": 0.9, "sparkle": 0.02}, [], []),
    "dragonite": ("Dragão de Natal", {"type": "ramp", "stops": [(100, 8, 22), (195, 30, 45), (255, 190, 150)], "keep": 0.1}, ["crown", "scarf_white"], []),
    "talonflame": ("Fênix de Inverno", {"type": "ramp", "stops": [(20, 60, 140), (60, 170, 230), (205, 245, 255)], "glow": True, "glow_at": 0.8}, [], []),
    "tinkaton": ("Guardião da Oficina", None, ["elf_hat", "bells_green"], []),
    "mightyena": ("Lobisomem da Neve", {"type": "split", "at": 0.3, "dark": [(110, 15, 25), (170, 35, 40)], "light": [(205, 212, 225), (255, 255, 255)]}, ["scarf_red"], []),
    "volcarona": ("Deus do Solstício", {"type": "ramp", "stops": [(150, 60, 10), (240, 170, 40), (255, 245, 180)], "glow": True, "glow_at": 0.78}, ["halo"], []),
    # ---- evoluções / pré-evoluções: cada uma com ideia própria
    "pichu": ("Ajudante do Papai Noel", None, ["beanie_red", "scarf"], []),
    "raichu": ("Cocheiro do Trenó", None, ["top_hat", "scarf_red"], []),
    "espeon": ("Estrela-Guia", {"type": "ramp", "stops": [(90, 50, 130), (200, 150, 230), (255, 235, 160)], "glow": True, "glow_at": 0.9}, ["star"], []),
    "flareon": ("Lareira Acesa", {"type": "ramp", "stops": [(90, 20, 10), (220, 80, 20), (255, 210, 120)], "shiny_stops": [(15, 25, 90), (50, 130, 235), (200, 240, 255)], "glow": True, "glow_at": 0.8}, ["scarf_white"], []),
    "jolteon": ("Luzinhas de Natal", None, ["scarf_red"], ["lights"]),
    "leafeon": ("Visco", {"type": "ramp", "stops": [(20, 70, 30), (80, 150, 70), (200, 235, 180)], "shiny_stops": [(120, 100, 40), (220, 200, 120), (250, 245, 215)], "dots": [((250, 250, 250), 0.03)]}, ["holly"], []),
    "vaporeon": ("Floco de Neve", {"type": "ramp", "stops": CRYSTAL, "glow": True, "sparkle": 0.05, "glow_at": 2}, ["ice_crown"], []),
    "munchlax": ("Panetone", {"type": "ramp", "stops": [(110, 60, 20), (200, 140, 60), (245, 215, 140)], "dots": [((200, 30, 40), 0.04), ((50, 150, 60), 0.03)]}, ["gold_cap"], []),
    "ralts": ("Coralzinho Natalino", None, ["earmuffs", "scarf_red"], []),
    "kirlia": ("Bailarina Quebra-Nozes", {"type": "ramp", "stops": [(150, 80, 140), (235, 170, 215), (255, 240, 250)], "sparkle": 0.03, "glow": True, "glow_at": 2}, ["tiara"], []),
    "gallade": ("Quebra-Nozes", {"type": "ramp", "stops": [(90, 10, 22), (190, 30, 40), (250, 225, 200)], "keep": 0.1, "dots": [((240, 200, 60), 0.015)]}, ["top_hat", "beard"], []),
    "charmander": ("Velinha de Natal", {"type": "ramp", "stops": [(200, 180, 150), (245, 235, 215), (255, 255, 250)], "keep": 0.12}, ["flame"], []),
    "charmeleon": ("Tronco de Natal", {"type": "ramp", "stops": [(60, 30, 14), (130, 70, 30), (240, 140, 50)], "bark": True, "glow": True, "glow_at": 0.92}, ["holly"], []),
    "snorunt": ("Esquimó", None, ["beanie", "earmuffs"], []),
    "glalie": ("Globo de Neve", {"type": "ramp", "stops": [(60, 120, 190), (170, 220, 250), (245, 252, 255)], "dots": [((255, 255, 255), 0.06)], "glow": True, "sparkle": 0.04, "glow_at": 2}, [], []),
    "gastly": ("Fumaça da Chaminé", {"type": "ramp", "stops": [(20, 20, 24), (80, 80, 88), (170, 170, 180)], "dots": [((255, 120, 40), 0.03)], "glow": True, "sparkle": 0.03, "glow_at": 2}, ["beanie_red"], []),
    "haunter": ("Fantasma de Marley", {"type": "ramp", "stops": [(20, 50, 40), (70, 140, 110), (180, 235, 210)], "glow": True, "glow_at": 0.9}, [], ["chains"]),
    "ivysaur": ("Poinsétia", {"shiny_stops": [(160, 150, 150), (240, 236, 236), (255, 255, 255)], "type": "ramp", "stops": [(15, 70, 35), (40, 130, 60), (110, 190, 100)], "dots": [((215, 25, 40), 0.06)]}, ["holly"], []),
    "venusaur": ("Pinheiro Iluminado", {"shiny_stops": [(40, 80, 110), (150, 200, 220), (250, 255, 255)], "type": "ramp", "stops": [(10, 50, 25), (30, 110, 50), (90, 170, 85)], "dots": [((250, 250, 250), 0.03)]}, ["star"], ["lights"]),
    "swablu": ("Algodão de Neve", {"type": "ramp", "stops": [(120, 160, 210), (205, 228, 250), (255, 255, 255)], "keep": 0.3}, ["earmuffs"], []),
    "larvitar": ("Carvão do Menino Levado", {"type": "ramp", "stops": [(15, 15, 18), (55, 55, 60), (110, 110, 118)]}, ["bow"], []),
    "pupitar": ("Embrulho Prateado", {"type": "ramp", "stops": [(90, 95, 110), (175, 180, 195), (245, 248, 255)], "glow": True, "glow_at": 0.95}, [], ["ribbon"]),
    "prinplup": ("Patinador do Gelo", {"type": "ramp", "stops": [(20, 50, 120), (80, 140, 220), (220, 240, 255)]}, ["scarf_white", "earmuffs"], []),
    "magikarp": ("Carpa Dourada de Ano-Novo", {"type": "ramp", "stops": GOLD, "glow": True, "glow_at": 0.9}, ["bow"], []),
    "electrode": ("Enfeite Dourado", {"type": "ramp", "stops": GOLD, "glow": True, "glow_at": 0.93}, ["gold_cap"], []),
    "staryu": ("Estrela Cadente", {"type": "ramp", "stops": [(80, 140, 200), (190, 230, 255), (255, 255, 255)], "glow": True, "glow_at": 0.8}, [], []),
    "mareep": ("Ovelhinha do Presépio", None, ["bells"], []),
    "flaaffy": ("Suéter Natalino", {"type": "stripes", "dir": "h", "colors": [(200, 25, 40), (245, 245, 245)], "width": 2, "keep": 0}, ["beanie"], []),
    "sentret": ("Biscoito de Açúcar", {"type": "ramp", "stops": [(190, 150, 110), (240, 215, 180), (255, 245, 235)], "dots": [((240, 120, 160), 0.04), ((120, 200, 240), 0.03)]}, ["bow"], []),
    "dratini": ("Fita de Presente", {"type": "ramp", "stops": [(110, 0, 18), (205, 22, 44), (255, 140, 150)]}, ["bow_gold"], []),
    "chingling": ("Sininho", {"type": "ramp", "stops": [(90, 95, 115), (190, 195, 210), (250, 250, 255)], "keep": 0.08, "glow": True, "glow_at": 0.95}, ["bow"], []),
    "igglybuff": ("Algodão-Doce", {"type": "stripes", "keep": 0, "colors": [(245, 150, 190), (255, 255, 255)], "width": 3}, ["bow"], []),
    "wigglytuff": ("Noite de Natal", None, ["beanie_red"], []),
    "ursaring": ("Urso de Pelúcia", None, ["bow"], []),
    "ursaluna": ("Urso Polar", {"type": "ramp", "stops": SNOW}, ["scarf_red"], []),
    "bibarel": ("Lenhador do Natal", {"type": "plaid", "colors": [(175, 25, 35), (35, 25, 30)], "width": 2, "keep": 0}, ["beanie_red"], []),
    "golduck": ("Mágico do Natal", {"type": "ramp", "stops": [(15, 25, 70), (45, 70, 160), (130, 170, 240)], "dots": [((255, 230, 120), 0.03)]}, ["top_hat"], ["cape"]),
    "togetic": ("Pombinha da Paz", {"type": "ramp", "stops": [(170, 178, 195), (240, 244, 250), (255, 255, 255)], "keep": 0.55}, ["holly"], []),
    "cleffa": ("Estrelinha do Presépio", {"type": "ramp", "stops": [(200, 170, 90), (250, 230, 150), (255, 252, 220)], "glow": True, "glow_at": 0.85}, ["star"], []),
    "clefable": ("Fada Açucarada", {"type": "ramp", "stops": [(180, 90, 140), (245, 175, 215), (255, 240, 250)], "dots": [((255, 255, 255), 0.04)]}, ["tiara"], []),
    "sealeo": ("Bola de Neve Rolante", {"type": "ramp", "stops": SNOW, "dots": [((200, 220, 240), 0.05)]}, ["scarf_red"], []),
    "walrein": ("Vovô Inverno", {"type": "ramp", "stops": [(15, 40, 100), (60, 110, 200), (200, 225, 255)]}, ["crown", "beard"], []),
    "polteageist": ("Chocolate Quente", {"type": "ramp", "stops": CHOC, "dots": [((255, 250, 240), 0.05)]}, ["holly"], []),
    "bonsly": ("Mudinha de Pinheiro", {"shiny_stops": [(40, 80, 110), (150, 200, 220), (250, 255, 255)], "type": "ramp", "stops": [(20, 70, 35), (50, 140, 65), (140, 205, 120)]}, ["star"], []),
    "sliggoo": ("Calda de Caramelo", {"type": "ramp", "stops": [(110, 55, 15), (200, 120, 40), (250, 200, 120)]}, ["bow"], []),
    "goodra": ("Gemada", {"type": "ramp", "stops": [(190, 150, 70), (245, 225, 160), (255, 250, 225)], "dots": [((150, 90, 40), 0.03)]}, ["holly", "scarf_red"], []),
    "drifblim": ("Balão do Desfile", {"type": "stripes", "keep": 0, "colors": [(200, 25, 40), (250, 250, 250)], "width": 4}, ["gold_cap"], []),
    "duskull": ("Lanterninha", {"type": "ramp", "stops": [(90, 50, 10), (220, 160, 50), (255, 240, 170)], "glow": True, "glow_at": 0.85}, [], []),
    "dusclops": ("Fantasma do Natal Presente", {"type": "ramp", "stops": [(15, 70, 30), (40, 140, 60), (150, 220, 140)], "dots": [((220, 30, 45), 0.03)]}, ["holly"], ["cape"]),
    "fletchling": ("Pintarroxo", {"type": "split", "at": 0.45, "dark": [(80, 50, 30), (140, 90, 55)], "light": [(220, 70, 30), (250, 140, 80)]}, ["scarf_white"], []),
    "fletchinder": ("Cardeal Natalino", {"type": "ramp", "stops": [(110, 0, 18), (200, 25, 40), (250, 120, 120)]}, ["holly"], []),
    "tinkatink": ("Aprendiz de Brinquedos", None, ["beanie_red"], []),
    "tinkatuff": ("Pintora de Brinquedos", {"type": "ramp", "stops": [(60, 30, 80), (170, 110, 200), (255, 220, 240)], "dots": [((230, 40, 50), 0.03), ((60, 170, 80), 0.03), ((70, 120, 240), 0.03)]}, [], ["backpack"]),
    "poochyena": ("Filhote de Presente", None, ["bow"], []),
    "larvesta": ("Vela de Inverno", {"type": "ramp", "stops": [(170, 150, 120), (240, 232, 215), (255, 255, 250)], "keep": 0.4, "glow": True, "glow_at": 0.95}, ["holly"], []),
}


# ======================================================================= construção
def tex_path(tid):
    ns, p = tid.split(":", 1)
    return f"assets/{ns}/{p}"


class Atlas:
    """Empacota as caixas UV dos acessórios abaixo da textura original."""
    def __init__(self, W, H):
        self.W0, self.H0 = W, H
        self.items = []

    def pack(self, cubes):
        need_w = max([2 * (abs(c["size"][0]) + abs(c["size"][2])) for c in cubes] + [self.W0])
        W = max(self.W0, ((need_w + 15) // 16) * 16)
        x, y, row = 0, self.H0, 0
        for c in sorted(cubes, key=lambda c: -(abs(c["size"][2]) + abs(c["size"][1]))):
            w, h, d = (abs(v) for v in c["size"])
            fw, fh = max(1, 2 * (w + d)), max(1, d + h)
            if x + fw > W:
                x, y, row = 0, y + row, 0
            c["uv"] = [x, y]
            x += fw
            row = max(row, fh)
        H = y + row
        H = ((H + 15) // 16) * 16
        return W, H


class Sources:
    """Assets vistos no jogo, só de fontes com licença que permite derivados:
    Cobblemon (CC BY-NC) + Mega Showdown/ZA Mega (CC BY-NC-SA) + packs embutidos ativos.
    Resource packs do Cobbleverse (ARR/licença própria) NÃO são usados."""
    BUILTIN = ["gyaradosjump", "uniqueshinyforms", "gyaradosjumpingmega", "regionbiasmsd", "regionbiasforms"]

    def __init__(self, jars):
        self.files = {}
        self.zips = [zipfile.ZipFile(j) for j in jars]
        layers = [(z, "") for z in self.zips]
        for b in self.BUILTIN:
            for z in self.zips:
                pre = f"resourcepacks/{b}/"
                if any(n.startswith(pre) for n in z.namelist()):
                    layers.append((z, pre))
        for z, pre in layers:
            for n in z.namelist():
                if n.endswith("/"):
                    continue
                if pre:
                    if not n.startswith(pre):
                        continue
                elif n.startswith("resourcepacks/"):
                    continue
                self.files[n[len(pre):]] = (z, n)
        self.by_name = {}
        for n in self.files:
            self.by_name.setdefault(n.rsplit("/", 1)[-1], []).append(n)
        self.species = {}
        for n in self.files:
            m = re.match(r"data/cobblemon/species/[^/]+/([^/]+)\.json$", n)
            if m:
                self.species[m.group(1)] = json.loads(self.read(n))
        self._anim = None
        self._res = None

    def read(self, n):
        z, real = self.files[n]
        return z.read(real)

    def find(self, folder, filename):
        for n in self.by_name.get(filename, []):
            if f"/bedrock/pokemon/{folder}/" in n:
                return n
        return None

    def resolvers(self, sid):
        if self._res is None:
            self._res = {}
            for n in self.files:
                if "/bedrock/pokemon/resolvers/" in n and n.endswith(".json"):
                    try:
                        j = json.loads(self.read(n))
                    except Exception:
                        continue
                    s = j.get("species", "").split(":")[-1]
                    self._res.setdefault(s, []).append((j.get("order", 0), n, j))
        return sorted(self._res.get(sid, []), key=lambda t: (t[0], t[1]))

    def anim_groups(self):
        if self._anim is None:
            self._anim = {}
            for n in self.files:
                if "/bedrock/pokemon/animations/" in n and n.endswith(".json"):
                    try:
                        keys = json.loads(self.read(n)).get("animations", {})
                    except Exception:
                        continue
                    for k in keys:
                        p = k.split(".")
                        if len(p) >= 3:
                            self._anim.setdefault(p[1], set()).add(n)
        return self._anim


def families(src):
    """Cada espécie das famílias escolhidas recebe o conceito mais próximo (normalmente o próprio)."""
    adj = {k: set() for k in src.species}
    for k, d in src.species.items():
        pe = (d.get("preEvolution") or "").split(" ")[0].lower()
        if pe in adj:
            adj[k].add(pe); adj[pe].add(k)
        for e in d.get("evolutions", []):
            r = (e.get("result") or "").split(" ")[0].lower()
            if r in adj:
                adj[k].add(r); adj[r].add(k)
    assign = {}
    for c in CONCEPTS:
        dist = {c: 0}
        q = [c]
        while q:
            x = q.pop(0)
            for y in adj[x]:
                if y not in dist:
                    dist[y] = dist[x] + 1
                    q.append(y)
        for y, dd in dist.items():
            if y not in assign or dd < assign[y][0]:
                assign[y] = (dd, c)
    sem = sorted(k for k, v in assign.items() if v[0] > 0)
    if sem:
        print("aviso: sem conceito próprio (herdam da família):", ", ".join(sem))
    return {k: v[1] for k, v in assign.items()}


ANIM_RE = re.compile(r"(bedrock\w*\(\s*['\"]?)([a-z0-9_]+)(['\"]?\s*,)")


def tex_ids(t):
    if isinstance(t, str):
        return [t]
    if isinstance(t, dict):
        return list(t.get("frames", []))
    return []


def build_species(src, out, sid, cid, made_anim):
    concept, spec, head_acc, body_acc = CONCEPTS[cid]
    res = src.resolvers(sid)
    if not res:
        raise RuntimeError("sem resolver")
    dex = res[0][1].split("/")[-2]
    allvars = [v for _, _, j in res for v in j.get("variations", [])]

    def effective(aspects):
        e = {}
        for v in allvars:
            if set(v.get("aspects", [])) <= set(aspects):
                for k in ("model", "texture", "poser", "layers"):
                    if k in v:
                        e[k] = v[k]
        return e

    models = {}

    def prep_model(mid):
        if mid in models:
            return models[mid]
        mname = mid.split(":")[1]
        f = src.find("models", mname + ".json")
        if not f:
            raise RuntimeError(f"modelo {mid} não encontrado")
        geo = json.loads(src.read(f))
        mdl = Model(geo)
        anc = mdl.anchors()
        acc = []
        lh = mdl.bones.get("locator_head", {})
        deitada = (lh.get("rotation") or [0, 0, 0])[0] <= -60
        if deitada:
            # cabeça modelada "deitada" (ex.: Charizard): o focinho aponta para +Y do modelo e o
            # topo do crânio é +Z. Monta o acessório num quadro "em pé" e gira de volta 90° em X.
            bn, lo, hi = anc["head"]
            up = (bn, [lo[0], lo[2], -hi[1]], [hi[0], hi[2], -lo[1]])
            for k in head_acc:
                for b in HEAD_ACC[k](up):
                    for c in b["cubes"]:
                        o, sz = c["origin"], c["size"]
                        c["origin"] = [o[0], round(-(o[2] + sz[2]), 3), o[1]]
                        c["size"] = [sz[0], sz[2], sz[1]]
                    pv = b["pivot"]
                    b["pivot"] = [pv[0], round(-pv[2], 3), pv[1]]
                    b.pop("rotation", None)
                    acc.append(b)
        else:
            for k in head_acc:
                acc += HEAD_ACC[k](anc["head"])
        for k in body_acc:
            acc += BODY_ACC[k](anc["body"])
        g = mdl.g
        W, H = g["description"]["texture_width"], g["description"]["texture_height"]
        cubes = [c for b in acc for c in b["cubes"]]
        W2, H2 = Atlas(W, H).pack(cubes) if cubes else (W, H)
        g["description"]["identifier"] += "_natal"
        g["description"]["texture_width"], g["description"]["texture_height"] = W2, H2
        for b in acc:
            nb = {k: v for k, v in b.items() if k != "cubes"}
            nb["cubes"] = [{k: v for k, v in c.items() if k not in ("paint", "glow")} for c in b["cubes"]]
            g["bones"].append(nb)
        nname = mname.replace(".geo", "") + "_natal"
        dst = out / f"assets/cobblemon/bedrock/pokemon/models/{dex}/{nname}.geo.json"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(json.dumps(geo, separators=(",", ":")), "utf-8", newline="\n")
        models[mid] = {"id": f"cobblemon:{nname}.geo", "W": W, "H": H, "W2": W2, "H2": H2, "acc": acc,
                       "path": str(dst.relative_to(out)).replace("\\", "/"), "stem": nname,
                       "head": anc["head"][0], "body": anc["body"][0]}
        return models[mid]

    posers = {}

    def prep_poser(pid):
        """Copia o poser e as animações com nome próprio (_natal): packs de terceiros
        que sobrescrevem posers/animações do Pokémon normal não afetam a skin."""
        if pid in posers:
            return posers[pid]
        pname = pid.split(":")[1]
        f = src.find("posers", pname + ".json")
        if not f:
            posers[pid] = pid
            return pid
        txt = src.read(f).decode("utf-8")
        groups = src.anim_groups()

        def rep(m):
            gname = m.group(2)
            if gname not in groups:
                return m.group(0)
            if gname not in made_anim:
                for af in sorted(groups[gname]):
                    data = json.loads(src.read(af))
                    anims = {k.replace(f"animation.{gname}.", f"animation.{gname}_natal.", 1): v
                             for k, v in data.get("animations", {}).items() if k.split(".")[1] == gname}
                    if anims:
                        data["animations"] = anims
                        stem = Path(af).name.replace(".animation.json", "").replace(".json", "")
                        adst = out / "assets/cobblemon/bedrock/pokemon/animations" / af.split("/")[-2] / (stem + "_natal.animation.json")
                        adst.parent.mkdir(parents=True, exist_ok=True)
                        adst.write_text(json.dumps(data, separators=(",", ":")), "utf-8", newline="\n")
                made_anim.add(gname)
            return m.group(1) + gname + "_natal" + m.group(3)
        txt = ANIM_RE.sub(rep, txt)
        pdst = out / f"assets/cobblemon/bedrock/pokemon/posers/{dex}/{pname}_natal.json"
        pdst.parent.mkdir(parents=True, exist_ok=True)
        pdst.write_text(txt, "utf-8", newline="\n")
        posers[pid] = f"cobblemon:{pname}_natal"
        return posers[pid]

    tex_models = {}
    for v in allvars:
        e = effective(v.get("aspects", []))
        if "model" in e:
            for t in tex_ids(e.get("texture")) + [x for ly in e.get("layers", []) for x in tex_ids(ly.get("texture"))]:
                tex_models.setdefault(t, set()).add(e["model"])

    texmade = {}

    def make_tex(tid, mid, paint, shiny):
        key = (tid, mid, paint, shiny)
        if key in texmade:
            return texmade[key]
        M = models[mid]
        try:
            src_img = Image.open(io.BytesIO(src.read(tex_path(tid)))).convert("RGBA")
        except KeyError:
            texmade[key] = (tid, None)
            return texmade[key]
        W, H, W2, H2 = M["W"], M["H"], M["W2"], M["H2"]
        if src_img.size != (W, H):
            src_img = src_img.resize((W, H), Image.NEAREST)
        img = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
        img.paste(src_img, (0, 0))
        glow = None
        if paint:
            glow = recolor(img, H, spec, random.Random(f"{sid}{shiny}"), shiny)
            prng = random.Random(f"{sid}acc{shiny}")
            for b in M["acc"]:
                for c in b["cubes"]:
                    fn = painter(c["paint"], prng, shiny)
                    paint_box(img, c["uv"], c["size"], fn)
                    if c.get("glow"):
                        glow = glow or Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
                        paint_box(glow, c["uv"], c["size"], fn)
        many = len(tex_models.get(tid, {mid})) > 1
        suffix = ("_" + M["stem"] if many else "_natal") if paint else "_" + M["stem"] + "_pad"
        if paint and shiny:
            suffix += "_s"          # nunca sobrescreve a versão normal quando a forma não tem textura shiny própria
        rel = tex_path(tid).replace(".png", suffix + ".png")
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        img.save(out / rel)
        nid = tid.replace(".png", suffix + ".png")
        gid = None
        if glow is not None:
            glow.save(out / rel.replace(".png", "_glow.png"))
            gid = nid.replace(".png", "_glow.png")
        texmade[key] = (nid, gid)
        return texmade[key]

    new_vars = []
    for v in allvars:
        asp = v.get("aspects", [])
        e = effective(asp)
        if "model" not in e or "texture" not in e:
            continue
        shiny = "shiny" in asp
        M = prep_model(e["model"])
        nv = {"aspects": ["natal"] + asp, "model": M["id"]}
        if "poser" in e:
            nv["poser"] = prep_poser(e["poser"])
        tex = e["texture"]
        if isinstance(tex, str):
            nid, gid = make_tex(tex, e["model"], True, shiny)
            nv["texture"] = nid
        else:
            fr = [make_tex(t, e["model"], True, shiny) for t in tex.get("frames", [])]
            nv["texture"] = dict(tex, frames=[x[0] for x in fr])
            gid = fr[0][1] if fr else None
        layers = []
        for ly in e.get("layers", []):
            ly2 = dict(ly)
            t = ly.get("texture")
            if isinstance(t, str):
                ly2["texture"] = make_tex(t, e["model"], False, shiny)[0]
            elif isinstance(t, dict):
                ly2["texture"] = dict(t, frames=[make_tex(x, e["model"], False, shiny)[0] for x in t.get("frames", [])])
            layers.append(ly2)
        if gid:
            layers.append({"name": "natal_glow", "texture": gid, "emissive": True, "translucent": True})
        nv["layers"] = layers
        new_vars.append(nv)

    rdst = out / f"assets/cobblemon/bedrock/pokemon/resolvers/{dex}/99_{sid}_natal.json"
    rdst.parent.mkdir(parents=True, exist_ok=True)
    rdst.write_text(json.dumps({"species": f"cobblemon:{sid}", "order": 99, "variations": new_vars}, indent=1),
                    "utf-8", newline="\n")

    def preview(asp):
        ea, es = effective(asp), effective(asp + ["shiny"])
        M = models[ea["model"]]
        return {"aspects": asp, "model": M["path"],
                "tex": tex_path(make_tex(tex_ids(ea["texture"])[0], ea["model"], True, False)[0]),
                "shiny": tex_path(make_tex(tex_ids(es["texture"])[0], es["model"], True, True)[0])}

    base = preview([])
    forms, seen = [], {effective([])["model"]}
    for v in allvars:
        asp = v.get("aspects", [])
        e = effective(asp)
        if "shiny" in asp or "model" not in e or e["model"] in seen:
            continue
        seen.add(e["model"])
        try:
            forms.append(preview(asp))
        except Exception:
            pass
    return dict(base, id=sid, concept=CONCEPTS[cid][0], base=cid, dex=dex, forms=forms,
                n_vars=len(new_vars), head_bone=models[effective([])["model"]]["head"],
                body_bone=models[effective([])["model"]]["body"])


def write_pack_files(out, species):
    (out / "pack.mcmeta").write_text(json.dumps({"pack": {
        "pack_format": 34, "supported_formats": {"min_inclusive": 34, "max_inclusive": 48},
        "description": "Evento de Natal - Pokémon natalinos (aspecto natal)"}}, indent=1, ensure_ascii=False),
        "utf-8", newline="\n")
    feat = out / "data/cobblemon/species_features/natal.json"
    feat.parent.mkdir(parents=True, exist_ok=True)
    feat.write_text(json.dumps({"default": False, "isAspect": True, "keys": ["natal"], "type": "flag"}), "utf-8", newline="\n")
    asg = out / "data/cobblemon/species_feature_assignments/natal.json"
    asg.parent.mkdir(parents=True, exist_ok=True)
    asg.write_text(json.dumps({"features": ["natal"], "pokemon": species}), "utf-8", newline="\n")
    (out / "CREDITOS.txt").write_text(
        "Pack de Natal do servidor (uso não comercial, sem monetização).\n\n"
        "Adapta modelos, texturas, posers e animações de:\n"
        "- Cobblemon (https://cobblemon.com) - Cobbled Studios - licença CC BY-NC 4.0\n"
        "- Cobblemon: Mega Showdown - YajatKaul e artistas creditados no projeto\n"
        "  (https://github.com/yajatkaul/CobblemonMegaShowdown) - assets sob CC BY-NC-SA 4.0\n"
        "  Licença: https://github.com/yajatkaul/CobblemonMegaShowdown/blob/main/LICENSE.md\n"
        "- Navas ZA Megas - natusue233 & YajatKaul - MEGA SHOWDOWN LICENSE\n\n"
        "Alterações: texturas recoloridas e acessórios natalinos adicionados aos modelos.\n"
        "As partes derivadas de Mega Showdown são distribuídas sob CC BY-NC-SA 4.0.\n", "utf-8", newline="\n")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    out = Path(sys.argv[1])
    src = Sources(sys.argv[2:])
    fam = families(src)
    only = set(a for a in sys.argv if a.startswith("--only=")) and None
    made_anim = set()
    manifest = []
    for sid in sorted(fam, key=lambda s: src.species[s].get("nationalPokedexNumber", 9999)):
        try:
            info = build_species(src, out, sid, fam[sid], made_anim)
            manifest.append(info)
            print(f"ok  {sid:12} {info['concept']:28} variações={info['n_vars']:3} formas={len(info['forms'])}")
        except Exception as e:
            print(f"ERRO {sid}: {type(e).__name__}: {e}")
    write_pack_files(out, [m["id"] for m in manifest])
    (out.parent / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), "utf-8")


if __name__ == "__main__":
    main()
