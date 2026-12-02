#!/usr/bin/env python3
"""Gera variantes natalinas (aspecto "natal") de Pokémon do Cobblemon.

Parte dos modelos/texturas oficiais do Cobblemon (licença CC BY-NC: uso não
comercial com crédito), adiciona acessórios (gorro, cachecol) como ossos novos
presos aos ossos originais e desenha os acessórios numa área nova da textura.

Uso:
  python gerar_natal.py <cobblemon.jar> <pasta_saida> [especie ...]
"""
import io
import json
import random
import sys
import zipfile
from pathlib import Path

from PIL import Image

# ------------------------------------------------------------------ cores
RED, RED_D, RED_L = (200, 22, 46), (150, 12, 32), (226, 60, 74)
WHITE, WHITE_D = (246, 246, 246), (214, 219, 228)
GREEN, GREEN_D = (32, 128, 64), (20, 92, 44)
GOLD = (240, 196, 64)


def rgba(c, a=255):
    return (*c, a)


# ------------------------------------------------------------------ pintura box-UV
def faces(u, v, w, h, d):
    """Retângulos (face -> x, y, largura, altura) do layout box-UV do Bedrock."""
    return {
        "up": (u + d, v, w, d), "down": (u + d + w, v, w, d),
        "east": (u, v + d, d, h), "north": (u + d, v + d, w, h),
        "west": (u + d + w, v + d, d, h), "south": (u + 2 * d + w, v + d, w, h),
    }


def paint_box(img, uv, size, painter):
    w, h, d = (int(round(s)) for s in size)
    for face, (x0, y0, fw, fh) in faces(int(uv[0]), int(uv[1]), w, h, d).items():
        for y in range(fh):
            for x in range(fw):
                img.putpixel((x0 + x, y0 + y), rgba(painter(face, x, y, fw, fh)))


def shade(c, face):
    k = {"up": 1.08, "down": 0.7, "north": 1.0, "south": 0.92, "east": 0.86, "west": 0.86}[face]
    return tuple(max(0, min(255, int(ch * k))) for ch in c)


def fur(rng):
    def p(face, x, y, fw, fh):
        return shade(WHITE_D if rng.random() < 0.22 else WHITE, face)
    return p


def felt(rng, dark_bottom=True):
    def p(face, x, y, fw, fh):
        c = RED
        r = rng.random()
        if r < 0.12:
            c = RED_D
        elif r < 0.2:
            c = RED_L
        if dark_bottom and face not in ("up", "down") and y == fh - 1:
            c = RED_D
        return shade(c, face)
    return p


def stripes(rng):
    def p(face, x, y, fw, fh):
        c = RED if (x // 2) % 2 == 0 else GREEN
        if face in ("up", "down"):
            c = RED if (x // 2) % 2 == 0 else GREEN
        if rng.random() < 0.1:
            c = RED_D if c == RED else GREEN_D
        return shade(c, face)
    return p


def scarf_tail(rng):
    def p(face, x, y, fw, fh):
        c = RED if (y // 2) % 2 == 0 else GREEN
        if y == fh - 1:
            c = WHITE  # franja
        return shade(c, face)
    return p


# ------------------------------------------------------------------ acessórios
def santa_hat(head_bone, top_y, half_w, z_center, uv0):
    """Gorro de Papai Noel em cima de `head_bone`.
    top_y: altura do topo da cabeça; half_w: metade da largura da cabeça."""
    u, v = uv0
    bw = 2 * half_w + 1                       # barra um pouco maior que a cabeça
    b1 = bw - 1
    b2, b3 = b1 - 2, b1 - 4
    zc2, zc3 = z_center + 0.5, z_center + 1            # o cone vai recuando para trás
    y1, y2, y3 = top_y + 1, top_y + 4, top_y + 6       # base de cada camada
    tip_y = top_y + 8
    bones = [
        # barra de pelúcia + corpo do gorro em camadas retas (cone sem buracos)
        {"name": "natal_hat", "parent": head_bone, "pivot": [0, top_y, z_center],
         "cubes": [
             {"origin": [-bw / 2, top_y - 1, z_center - bw / 2], "size": [bw, 2, bw],
              "uv": [u, v], "inflate": 0.05, "_paint": "fur"},
             {"origin": [-b1 / 2, y1, z_center - b1 / 2], "size": [b1, 3, b1],
              "uv": [u + 4 * bw, v], "_paint": "felt"},
             {"origin": [-b2 / 2, y2, zc2 - b2 / 2], "size": [b2, 2, b2],
              "uv": [u + 4 * bw + 4 * b1, v], "_paint": "felt"},
             {"origin": [-b3 / 2, y3, zc3 - b3 / 2], "size": [b3, 2, b3],
              "uv": [u, v + 14], "_paint": "felt"},
         ]},
        # ponta dobrada para trás, presa no topo do cone
        {"name": "natal_hat_tip", "parent": "natal_hat", "pivot": [0, tip_y, zc3 + 1],
         "rotation": [-115, 0, 0],
         "cubes": [{"origin": [-1.5, tip_y - 0.5, zc3 - 0.5], "size": [3, 4, 3],
                    "uv": [u + 4 * b3, v + 14], "_paint": "felt"}]},
        # pompom na ponta
        {"name": "natal_pompom", "parent": "natal_hat_tip", "pivot": [0, tip_y + 3.5, zc3 + 1],
         "cubes": [{"origin": [-1.5, tip_y + 3.5, zc3 - 0.5], "size": [3, 3, 3],
                    "uv": [u + 4 * b3 + 12, v + 14], "inflate": 0.35, "_paint": "fur"}]},
    ]
    return bones


def scarf(neck_bone, y, half_w, z_front, z_back, uv0):
    u, v = uv0
    w = 2 * half_w
    d = z_back - z_front
    return [
        {"name": "natal_scarf", "parent": neck_bone, "pivot": [0, y + 1, (z_front + z_back) / 2],
         "cubes": [{"origin": [-half_w, y, z_front], "size": [w, 2, d], "uv": [u, v],
                    "inflate": 0.1, "_paint": "stripes"}]},
        {"name": "natal_scarf_tail", "parent": "natal_scarf", "pivot": [half_w / 2, y, z_front - 0.2],
         "rotation": [12, 0, -10],
         "cubes": [{"origin": [half_w / 2 - 1, y - 4, z_front - 0.7], "size": [2, 4, 1],
                    "uv": [u + 2 * (w + d) + 2, v], "_paint": "tail"}]},
    ]


# ------------------------------------------------------------------ configuração por espécie
# head: osso da cabeça, topo da cabeça (y), meia largura, centro z
# neck: osso onde o cachecol prende, y do cachecol, meia largura, z frente/trás
SPECIES = {
    "pikachu": {
        "dex": "0025_pikachu",
        "models": {"male": "pikachu_male", "female": "pikachu_female"},
        "poser": "cobblemon:pikachu",
        "textures": {"base": "pikachu", "shiny": "pikachu_shiny",
                     "emissive": "pikachu_emissive", "emissive_shiny": "pikachu_emissive_shiny",
                     "alpha": "pikachu_alpha"},
        "hat": ("head_angle", 19.5, 4.5, 0),
        "scarf": ("torso2", 10.5, 5, -4, 5),
    },
}


def strip_private(bones):
    for b in bones:
        for c in b.get("cubes", []):
            c.pop("_paint", None)
            c["uv"] = [int(c["uv"][0]), int(c["uv"][1])]
    return bones


def build(jar, out, name):
    cfg = SPECIES[name]
    z = zipfile.ZipFile(jar)
    tex_dir = f"assets/cobblemon/textures/pokemon/{cfg['dex']}"
    rng = random.Random(name)

    # ---- acessórios (mesmos ossos para macho/fêmea)
    extra = santa_hat(*cfg["hat"], uv0=(0, 64)) + scarf(*cfg["scarf"], uv0=(0, 96))
    painters = {"fur": fur(rng), "felt": felt(rng), "stripes": stripes(rng), "tail": scarf_tail(rng)}

    # ---- modelos
    model_ids = {}
    for sex, mname in cfg["models"].items():
        src = f"assets/cobblemon/bedrock/pokemon/models/{cfg['dex']}/{mname}.geo.json"
        geo = json.loads(z.read(src))
        g = geo["minecraft:geometry"][0]
        g["description"]["identifier"] = f"geometry.{mname}_natal"
        g["description"]["texture_height"] = 128          # área nova embaixo
        g["bones"] += strip_private(json.loads(json.dumps(extra)))
        dst = out / f"assets/cobblemon/bedrock/pokemon/models/{cfg['dex']}/{mname}_natal.geo.json"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(json.dumps(geo, indent=1), "utf-8", newline="\n")
        model_ids[sex] = f"cobblemon:{mname}_natal.geo"

    # ---- texturas: dobra a altura e pinta os acessórios na parte nova
    def extended(tex, paint):
        im = Image.open(io.BytesIO(z.read(f"{tex_dir}/{tex}.png"))).convert("RGBA")
        w, h = im.size
        new = Image.new("RGBA", (w, h * 2), (0, 0, 0, 0))
        new.paste(im, (0, 0))
        if paint:
            for b in extra:
                for c in b.get("cubes", []):
                    paint_box(new, c["uv"], c["size"], painters[c["_paint"]])
        return new

    tdst = out / tex_dir
    tdst.mkdir(parents=True, exist_ok=True)
    t = cfg["textures"]
    names = {}
    for key, paint in (("base", True), ("shiny", True), ("emissive", False),
                       ("emissive_shiny", False), ("alpha", False)):
        if key in t:
            fn = f"{t[key]}_natal.png"
            extended(t[key], paint).save(tdst / fn)
            names[key] = f"cobblemon:textures/pokemon/{cfg['dex']}/{fn}"

    # ---- resolver (aspecto "natal")
    def layers(em):
        return [{"name": "emissive", "texture": names[em], "emissive": True, "translucent": False}] \
            if em in names else []
    var = []
    for sex, extra_aspects in (("male", []), ("female", ["female"])):
        var.append({"aspects": ["natal"] + extra_aspects, "model": model_ids[sex],
                    "poser": cfg["poser"], "texture": names["base"], "layers": layers("emissive")})
        var.append({"aspects": ["natal", "shiny"] + extra_aspects,
                    "texture": names["shiny"], "layers": layers("emissive_shiny")})
    if "alpha" in names:
        var.append({"aspects": ["natal", "alpha_eyes"], "layers": [
            {"name": "alpha_eyes", "texture": names["alpha"], "emissive": True}]})
    res = {"species": f"cobblemon:{name}", "order": 10, "variations": var}
    rdst = out / f"assets/cobblemon/bedrock/pokemon/resolvers/{cfg['dex']}/10_{name}_natal.json"
    rdst.parent.mkdir(parents=True, exist_ok=True)
    rdst.write_text(json.dumps(res, indent=1), "utf-8", newline="\n")
    print(f"{name}: modelos {list(model_ids.values())}, texturas {len(names)}")


def write_pack_files(out, species):
    (out / "pack.mcmeta").write_text(json.dumps({"pack": {
        "pack_format": 34, "supported_formats": {"min_inclusive": 34, "max_inclusive": 48},
        "description": "Evento de Natal - Pokémon natalinos (aspecto natal)"}}, indent=1, ensure_ascii=False),
        "utf-8", newline="\n")
    feat = out / "data/cobblemon/species_features/natal.json"
    feat.parent.mkdir(parents=True, exist_ok=True)
    feat.write_text(json.dumps({"default": False, "isAspect": True, "keys": ["natal"], "type": "flag"}),
                    "utf-8", newline="\n")
    asg = out / "data/cobblemon/species_feature_assignments/natal.json"
    asg.parent.mkdir(parents=True, exist_ok=True)
    asg.write_text(json.dumps({"features": ["natal"], "pokemon": species}), "utf-8", newline="\n")
    (out / "CREDITOS.txt").write_text(
        "Modelos e texturas base: Cobblemon (https://cobblemon.com), licença Creative Commons\n"
        "Atribuição-NãoComercial. Este pack é uma adaptação não comercial: adiciona acessórios\n"
        "natalinos (gorro, cachecol) aos modelos originais.\n", "utf-8", newline="\n")


def main():
    jar, out = sys.argv[1], Path(sys.argv[2])
    species = sys.argv[3:] or list(SPECIES)
    for s in species:
        build(jar, out, s)
    write_pack_files(out, species)


if __name__ == "__main__":
    main()
