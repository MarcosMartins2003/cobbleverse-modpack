#!/usr/bin/env python3
"""Gera o Evento de Natal do servidor (Cobblemon 1.8.4 / Minecraft 1.21.1).

Saídas (dentro do modpack, sincronizadas automaticamente pelo GitHub Actions):
  datapacks/Natal-Base.zip           permanente: aspecto "natal" + calendário + presentes
  datapacks/Natal-Spawns.zip         spawns natalinos (desligados com --encerrado)
  config/cobbleverse/Natal-RP.zip    resource pack obrigatório (Global Packs): skins + presente

Uso:
  python gerar_evento.py <raiz_do_modpack> <pasta Natal-Skins> <cobblemon.jar>
  python gerar_evento.py <raiz_do_modpack> <pasta Natal-Skins> <cobblemon.jar> --encerrado

--encerrado: gera o Natal-Spawns com todos os spawns "enabled": false (fim do evento).
Os Pokémon natalinos já capturados continuam com a skin para sempre (aspecto salvo no Pokémon).
"""
import io
import json
import re
import sys
import zipfile
from pathlib import Path

from PIL import Image

FATOR_SPAWN = 0.25        # natal = 25% do peso do spawn normal (~1 natal a cada 5 daquela espécie)
DATA_FORMAT = 48          # datapack 1.21.1
RP_FORMAT = 34            # resource pack 1.21.1
CHANCE_PRESENTE = 1       # % de ganhar Presente por batalha vencida
MODEL_PRESENTE = 7001     # custom_model_data do item Presente

PRESENTE_ITEM = ("minecraft:paper["
                 "minecraft:custom_name='{\"text\":\"Presente de Natal\",\"color\":\"red\",\"bold\":true,\"italic\":false}',"
                 "minecraft:lore=['{\"text\":\"Segure o botão direito para abrir\",\"color\":\"gray\",\"italic\":false}',"
                 "'{\"text\":\"Evento de Natal 2026\",\"color\":\"green\",\"italic\":false}'],"
                 "minecraft:food={nutrition:0,saturation:0f,can_always_eat:true,eat_seconds:0.8f},"
                 "minecraft:custom_data={xmas_presente:1b},"
                 f"minecraft:custom_model_data={MODEL_PRESENTE},"
                 "minecraft:max_stack_size=64]")


# --------------------------------------------------------------------------- prêmios
def bola(n, tipo):
    return [f"give @s cobblemon:{tipo} {n}"]


def item(n, iid):
    return [f"give @s cobblemon:{iid} {n}"]


def presentes(n):
    return [f"give @s {PRESENTE_ITEM} {n}"]


def poke(sp, lvl, shiny=False):
    s = " shiny=yes" if shiny else ""
    return [f"pokegiveother @s {sp} natal level={lvl}{s}"]


NOMES = {}  # preenchido com os conceitos do manifest


def pk(sp, lvl, shiny=False):
    nome = sp.capitalize() + " Natal" + (" SHINY" if shiny else "") + f" (nv. {lvl})"
    return nome, poke(sp, lvl, shiny)


# (descrição, comandos)
def dia(*partes):
    desc, cmds = [], []
    for p in partes:
        desc.append(p[0]); cmds += p[1]
    return " + ".join(desc), cmds


def P(n):
    return (f"{n} Presente{'s' if n > 1 else ''}", presentes(n))


def MB(n):
    return (f"{n} Master Ball", bola(n, "master_ball"))


def RC(n):
    return (f"{n} Rare Candy", item(n, "rare_candy"))


def XL(n):
    return (f"{n} Exp. Candy XL", item(n, "exp_candy_xl"))


def EL(n):
    return (f"{n} Exp. Candy L", item(n, "exp_candy_l"))


AP = ("Ability Patch", item(1, "ability_patch"))
AP2 = ("2 Ability Patch", item(2, "ability_patch"))
AC = ("Ability Capsule", item(1, "ability_capsule"))
UB10 = ("10 Ultra Ball", bola(10, "ultra_ball"))

CALENDARIO = {
    1: dia(UB10, P(1)),
    2: dia(pk("pikachu", 15)),
    3: dia(RC(5)),
    4: dia(P(2)),
    5: dia(pk("eevee", 15)),
    6: dia(AC, EL(3)),
    7: dia(("15 Ultra Ball", bola(15, "ultra_ball")), P(1)),
    8: dia(P(3)),
    9: dia(pk("charmander", 15)),
    10: dia(RC(10)),
    11: dia(pk("snorunt", 20)),
    12: dia(AP),
    13: dia(XL(3)),
    14: dia(pk("riolu", 25, True)),
    15: dia(P(4)),
    16: dia(pk("dratini", 20)),
    17: dia(AC, RC(5)),
    18: dia(RC(15)),
    19: dia(pk("togepi", 15)),
    20: dia(AP, XL(5)),
    21: dia(pk("gastly", 25, True)),
    22: dia(P(5)),
    23: dia(P(3), EL(5)),
    24: dia(pk("larvitar", 30, True), P(5)),
    25: dia(pk("delibird", 50, True), MB(1), AP2),
    26: dia(RC(20), XL(5)),
    27: dia(pk("eevee", 30, True)),
    28: dia(pk("snorlax", 40, True), AP),
    29: dia(pk("ralts", 30, True), P(3)),
    30: dia(pk("pikachu", 50, True), MB(1), P(10)),
}
TITULO_DIA = {1: "Boas-vindas", 7: "Fim da semana 1", 14: "Fim da semana 2", 21: "Fim da semana 3",
              24: "Véspera de Natal", 25: "NATAL!", 30: "FINAL"}
BONUS = [(10, "3 Presentes + 5 Rare Candy", presentes(3) + item(5, "rare_candy")),
         (20, "Vulpix Natal SHINY (nv. 40)", poke("vulpix", 40, True)),
         (25, "Dratini Natal SHINY (nv. 40)", poke("dratini", 40, True))]

# Presente: rolagem 1..1000
TABELA_PRESENTE = [  # (peso, descrição, comandos, anunciar)
    (5, "um Pokémon de Natal SHINY", ["function xmas:presente/natal_shiny"], True),
    (3, "uma Master Ball", bola(1, "master_ball"), True),
    (25, "um Ability Patch", item(1, "ability_patch"), True),
    (40, "um Pokémon de Natal", ["function xmas:presente/natal"], False),
    (50, "uma Ability Capsule", item(1, "ability_capsule"), False),
    (100, "3 Rare Candy", item(3, "rare_candy"), False),
    (120, "1 Exp. Candy XL", item(1, "exp_candy_xl"), False),
    (200, "2 Exp. Candy L", item(2, "exp_candy_l"), False),
    (207, "5 Ultra Ball", bola(5, "ultra_ball"), False),
    (250, "8 Great Ball", bola(8, "great_ball"), False),
]
assert sum(t[0] for t in TABELA_PRESENTE) == 1000


# --------------------------------------------------------------------------- utilidades
def tellraw(sel, comp):
    return f"tellraw {sel} {json.dumps(comp, ensure_ascii=False)}"


PREFIXO = [{"text": "[", "color": "dark_green"}, {"text": "Natal", "color": "red", "bold": True},
           {"text": "] ", "color": "dark_green"}]


def msg(sel, *comps):
    return tellraw(sel, ["", *PREFIXO, *comps])


class Pack:
    def __init__(self):
        self.files = {}

    def add(self, path, content):
        if isinstance(content, (dict, list)):
            content = json.dumps(content, indent=1, ensure_ascii=False)
        if isinstance(content, str):
            content = content.replace("\r\n", "\n").encode("utf-8")
        self.files[path] = content

    def fn(self, name, lines):
        self.add(f"data/xmas/function/{name}.mcfunction", "\n".join(lines) + "\n")

    def save(self, dst):
        dst.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(self.files):
                zi = zipfile.ZipInfo(p, date_time=(2026, 12, 1, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(zi, self.files[p])


# --------------------------------------------------------------------------- Natal-Base
def gerar_base(species, base_species, manifest):
    p = Pack()
    p.add("pack.mcmeta", {"pack": {"pack_format": DATA_FORMAT,
                                   "description": "Evento de Natal - base permanente (aspecto natal, calendário, presentes)"}})
    # aspecto natal (permanente: mantém a skin de quem capturou)
    p.add("data/cobblemon/species_features/natal.json",
          {"default": False, "isAspect": True, "keys": ["natal"], "type": "flag"})
    p.add("data/cobblemon/species_feature_assignments/natal.json", {"features": ["natal"], "pokemon": species})

    p.add("data/minecraft/tags/function/load.json", {"values": ["xmas:load"]})
    p.add("data/minecraft/tags/function/tick.json", {"values": ["xmas:tick"]})

    objs = ["scoreboard objectives add xmas_cfg dummy",
            "scoreboard objectives add xmas_ult dummy",
            "scoreboard objectives add xmas_total dummy",
            "scoreboard objectives add xmas_rng dummy",
            "scoreboard objectives add calendario trigger",
            "scoreboard objectives add xmas_vit minecraft.custom:cobblemon.battles_won",
            "scoreboard objectives add xmas_saiu minecraft.custom:minecraft.leave_game",
            "scoreboard objectives add xmas_esp dummy"]
    objs += [f"scoreboard objectives add xmas_d{d} dummy" for d in range(1, 31)]
    p.fn("load", objs + [
        f"execute unless score #chance_presente xmas_cfg matches 0.. run scoreboard players set #chance_presente xmas_cfg {CHANCE_PRESENTE}",
        "execute unless score #dia_atual xmas_cfg matches 0.. run scoreboard players set #dia_atual xmas_cfg 0",
        # primeira vez que o servidor carrega o pack: o evento liga sozinho (02/12 = dia 2)
        "execute unless score #ativo xmas_cfg matches 0.. run function xmas:ligar",
        "execute unless score #presentes xmas_cfg matches 0.. run scoreboard players set #presentes xmas_cfg 0",
    ])

    p.fn("tick", [
        "execute if score #ativo xmas_cfg matches 1 run function xmas:tick_ativo",
        # presentes desligados: zera o contador de vitórias para não acumular
        "execute unless score #presentes xmas_cfg matches 1 run scoreboard players set @a[scores={xmas_vit=1..}] xmas_vit 0",
    ])
    p.fn("tick_ativo", [
        "scoreboard players add @a xmas_ult 0",
        "scoreboard players add @a xmas_total 0",
        "scoreboard players enable @a calendario",
        "execute as @a[scores={calendario=1..}] run function xmas:calendario/mostrar",
        "execute if score #dia_atual xmas_cfg matches 1..30 as @a if score @s xmas_ult < #dia_atual xmas_cfg run function xmas:calendario/receber_se_inicial",
        # aviso ao entrar (3 s depois, para o chat já estar aberto e o prêmio já entregue)
        "execute if score #presentes xmas_cfg matches 1 as @a[scores={xmas_vit=1..}] run function xmas:presente/vitoria",
        "execute as @a[scores={xmas_saiu=1..}] run function xmas:entrada/detectou",
        "execute as @a[tag=!xmas_visto] run function xmas:entrada/detectou",
        "scoreboard players remove @a[scores={xmas_esp=1..}] xmas_esp 1",
        "execute as @a[scores={xmas_esp=1}] run function xmas:entrada/mensagem",
    ])

    # ---- administração
    p.fn("ligar", [
        "scoreboard players set #ativo xmas_cfg 1",
        "scoreboard players set #presentes xmas_cfg 1",
        "execute unless score #dia_atual xmas_cfg matches 1.. run scoreboard players set #dia_atual xmas_cfg 2",
        msg("@a", {"text": "O Evento de Natal começou! ", "color": "gold", "bold": True},
            {"text": "Entre todo dia para ganhar o prêmio do calendário (", "color": "white"},
            {"text": "/trigger calendario", "color": "yellow"},
            {"text": "). Pokémon natalinos estão aparecendo pelo mundo!", "color": "white"}),
        "execute as @a at @s run playsound minecraft:entity.player.levelup master @s ~ ~ ~ 1 1.4",
    ])
    p.fn("desligar", [
        "scoreboard players set #presentes xmas_cfg 0",
        "scoreboard players set #ativo xmas_cfg 0",
        msg("@a", {"text": "O Evento de Natal terminou. Obrigado por participar! ", "color": "gold"},
            {"text": "Os Pokémon natalinos que você capturou continuam com a skin para sempre.", "color": "white"}),
    ])
    p.fn("calendario/status", [
        tellraw("@s", ["", *PREFIXO, {"text": "Dia atual: ", "color": "white"},
                       {"score": {"name": "#dia_atual", "objective": "xmas_cfg"}, "color": "gold"},
                       {"text": " | ativo: ", "color": "white"}, {"score": {"name": "#ativo", "objective": "xmas_cfg"}, "color": "gold"},
                       {"text": " | presentes: ", "color": "white"}, {"score": {"name": "#presentes", "objective": "xmas_cfg"}, "color": "gold"},
                       {"text": " | chance por vitória: ", "color": "white"}, {"score": {"name": "#chance_presente", "objective": "xmas_cfg"}, "color": "gold"},
                       {"text": "%", "color": "gold"}]),
    ])
    p.fn("calendario/proximo_dia", [
        # chamado pelo painel todo dia à meia-noite; depois do dia 30 encerra os presentes sozinho
        "execute if score #ativo xmas_cfg matches 1 if score #dia_atual xmas_cfg matches 30.. run function xmas:desligar",
        "execute if score #ativo xmas_cfg matches 1 if score #dia_atual xmas_cfg matches ..29 run scoreboard players add #dia_atual xmas_cfg 1",
        "execute if score #ativo xmas_cfg matches 1 run function xmas:calendario/anunciar_dia",
    ])
    p.fn("calendario/anunciar_dia", [
        msg("@a", {"text": "Novo dia no calendário de Natal: ", "color": "white"},
            {"text": "dia ", "color": "gold"}, {"score": {"name": "#dia_atual", "objective": "xmas_cfg"}, "color": "gold"},
            {"text": "! Quem estiver online já recebeu. ", "color": "white"},
            {"text": "/trigger calendario", "color": "yellow"}),
    ])
    p.fn("entrada/detectou", ["scoreboard players set @s xmas_saiu 0", "tag @s add xmas_visto",
                              "scoreboard players set @s xmas_esp 60"])
    ent = [tellraw("@s", {"text": " "}),
           msg("@s", {"text": "O Evento de Natal está acontecendo! ", "color": "gold", "bold": True},
               {"text": "Dia ", "color": "white"}, {"score": {"name": "#dia_atual", "objective": "xmas_cfg"}, "color": "yellow"},
               {"text": " de 30 (até 30/12).", "color": "white"})]
    for d in range(1, 31):
        hoje = CALENDARIO[d][0]
        ent.append(f"execute if entity @s[advancements={{cobblemon:root=true}}] if score #dia_atual xmas_cfg matches {d} run " + tellraw("@s", [
            "", {"text": "  ✔ Prêmio de hoje: ", "color": "green"}, {"text": hoje, "color": "white"}]))
        if d < 30:
            ent.append(f"execute if score #dia_atual xmas_cfg matches {d} run " + tellraw("@s", [
                "", {"text": "  ➜ Entre amanhã e ganhe: ", "color": "gold"}, {"text": CALENDARIO[d + 1][0], "color": "yellow"}]))
        else:
            ent.append(f"execute if score #dia_atual xmas_cfg matches 30 run " + tellraw("@s", [
                "", {"text": "  ★ Último dia do evento! Hoje também saem os bônus por dias pegos.", "color": "gold"}]))
    ent.append("execute unless entity @s[advancements={cobblemon:root=true}] run " + tellraw("@s", [
        "", {"text": "  ⚠ Escolha seu Pokémon inicial para começar a receber os prêmios do calendário!", "color": "red", "bold": True}]))
    ent.append(tellraw("@s", ["", {"text": "  Dias pegos: ", "color": "gray"},
                              {"score": {"name": "@s", "objective": "xmas_total"}, "color": "yellow"},
                              {"text": "/30  •  ", "color": "gray"},
                              {"text": "[ver calendário]", "color": "aqua", "underlined": True,
                               "clickEvent": {"action": "run_command", "value": "/trigger calendario"},
                               "hoverEvent": {"action": "show_text", "contents": "Clique para ver todos os prêmios"}}]))
    p.fn("entrada/mensagem", ent)
    p.fn("dar_presente", [f"give @s {PRESENTE_ITEM} 1"])

    # ---- calendário: receber
    rec = [
        # abertura atrasada: o evento começa no dia 3; quem entra até o dia 3 recebe os dias 1, 2 e 3
        "execute if score @s xmas_ult matches 0 if score #dia_atual xmas_cfg matches ..3 run function xmas:calendario/abertura",
        "execute if score @s xmas_ult < #dia_atual xmas_cfg run function xmas:calendario/hoje",
    ]
    p.fn("calendario/receber", rec)
    # só entrega depois de escolher o Pokémon inicial (cobblemon:root = critério pick_starter)
    p.fn("calendario/receber_se_inicial", [
        "execute if entity @s[advancements={cobblemon:root=true}] run function xmas:calendario/receber"])
    p.fn("calendario/abertura", [
        f"execute if score #dia_atual xmas_cfg matches {d}.. unless score @s xmas_d{d} matches 1 run function xmas:dias/d{d}"
        for d in (1, 2)] + ["scoreboard players operation @s xmas_ult = #dia_atual xmas_cfg",
                            "execute if score #dia_atual xmas_cfg matches 3 run function xmas:dias/d3"])
    p.fn("calendario/hoje", [f"execute if score #dia_atual xmas_cfg matches {d} run function xmas:dias/d{d}" for d in range(1, 31)]
         + ["scoreboard players operation @s xmas_ult = #dia_atual xmas_cfg"])

    for d, (desc, cmds) in CALENDARIO.items():
        tit = TITULO_DIA.get(d)
        lines = [f"scoreboard players set @s xmas_d{d} 1", "scoreboard players add @s xmas_total 1"] + cmds
        lines.append(msg("@s", {"text": f"Calendário - dia {d}" + (f" ({tit})" if tit else "") + ": ", "color": "gold", "bold": True},
                         {"text": desc, "color": "white"}))
        lines.append("execute at @s run playsound minecraft:block.note_block.chime master @s ~ ~ ~ 1 1.2")
        if d == 30:
            lines.append("function xmas:calendario/bonus")
        p.fn(f"dias/d{d}", lines)

    bon = [msg("@s", {"text": "Bônus de assiduidade: você pegou ", "color": "gold"},
               {"score": {"name": "@s", "objective": "xmas_total"}, "color": "yellow"},
               {"text": " dias do calendário!", "color": "gold"})]
    for minimo, desc, cmds in BONUS:
        bon += [f"execute if score @s xmas_total matches {minimo}.. run {c}" for c in cmds]
        bon.append(f"execute if score @s xmas_total matches {minimo}.. run " +
                   msg("@s", {"text": f"  {minimo}+ dias: ", "color": "green"}, {"text": desc, "color": "white"}))
    p.fn("calendario/bonus", bon)

    # ---- calendário: grade (/trigger calendario)
    mostrar = ["scoreboard players set @s calendario 0"]
    for d in range(1, 31):
        desc = CALENDARIO[d][0]
        hover = {"text": f"Dia {d}: {desc}"}
        base = {"text": f" {d:02d} ", "hoverEvent": {"action": "show_text", "contents": hover}}
        def comp(color, **kw):
            c = dict(base, color=color, **kw)
            return json.dumps(c, ensure_ascii=False).replace("'", "\\'")
        mostrar.append(f"data modify storage xmas:ui d{d} set value '{comp('dark_gray')}'")
        mostrar.append(f"execute if score @s xmas_d{d} matches 1 run data modify storage xmas:ui d{d} set value '{comp('green', bold=True)}'")
        mostrar.append(f"execute if score #dia_atual xmas_cfg matches {d} unless score @s xmas_d{d} matches 1 run "
                       f"data modify storage xmas:ui d{d} set value '{comp('gold', bold=True)}'")
    mostrar.append(msg("@s", {"text": "Calendário de Natal", "color": "gold", "bold": True},
                       {"text": "  (passe o mouse no dia para ver o prêmio)", "color": "gray"}))
    for linha in range(5):
        comps = [""]
        for c in range(6):
            d = linha * 6 + c + 1
            comps.append({"nbt": f"d{d}", "storage": "xmas:ui", "interpret": True})
        mostrar.append(tellraw("@s", comps))
    mostrar.append(tellraw("@s", ["", {"text": " ■ pego ", "color": "green"}, {"text": "■ hoje ", "color": "gold"},
                                  {"text": "■ perdido/futuro", "color": "dark_gray"}, {"text": "   Dias pegos: ", "color": "white"},
                                  {"score": {"name": "@s", "objective": "xmas_total"}, "color": "yellow"},
                                  {"text": "/30", "color": "white"}]))
    p.fn("calendario/mostrar", mostrar)

    # ---- presentes: calendário + chance por batalha vencida; abrir = "comer" o item
    p.fn("presente/vitoria", [
        "scoreboard players remove @s xmas_vit 1",
        "execute store result score @s xmas_rng run random value 1..100",
        "execute if score @s xmas_rng <= #chance_presente xmas_cfg run function xmas:presente/ganhar",
        "execute if score @s xmas_vit matches 1.. run function xmas:presente/vitoria",
    ])
    p.fn("presente/ganhar", [
        f"give @s {PRESENTE_ITEM} 1",
        "title @s actionbar {\"text\":\"Você ganhou um Presente de Natal!\",\"color\":\"red\",\"bold\":true}",
        "execute at @s run playsound minecraft:entity.experience_orb.pickup master @s ~ ~ ~ 1 1.6",
        msg("@s", {"text": "Sorte! A batalha te deu um ", "color": "white"}, {"text": "Presente de Natal", "color": "red", "bold": True},
            {"text": "!", "color": "white"}),
    ])
    p.add("data/xmas/advancement/abrir_presente.json", {
        "criteria": {"abrir": {"trigger": "minecraft:consume_item", "conditions": {
            "item": {"items": "minecraft:paper", "predicates": {"minecraft:custom_data": "{xmas_presente:1b}"}}}}},
        "rewards": {"function": "xmas:presente/abrir"}})
    ab = ["advancement revoke @s only xmas:abrir_presente",
          "execute store result score @s xmas_rng run random value 1..1000",
          "execute at @s run playsound minecraft:entity.player.levelup master @s ~ ~ ~ 0.7 1.8",
          "execute at @s run particle minecraft:happy_villager ~ ~1 ~ 0.4 0.5 0.4 0 20"]
    acc = 0
    for peso, desc, cmds, anunciar in TABELA_PRESENTE:
        lo, hi = acc + 1, acc + peso
        acc = hi
        cond = f"execute if score @s xmas_rng matches {lo}..{hi} run "
        ab += [cond + c for c in cmds]
        ab.append(cond + msg("@s", {"text": "Você abriu o presente e ganhou ", "color": "white"}, {"text": desc + "!", "color": "gold"}))
        if anunciar:
            ab.append(cond + msg("@a", {"selector": "@s", "color": "yellow"}, {"text": " abriu um Presente e ganhou ", "color": "white"},
                                 {"text": desc + "!", "color": "gold", "bold": True}))
    p.fn("presente/abrir", ab)
    n = len(base_species)
    p.fn("presente/natal", ["execute store result score @s xmas_rng run random value 1.." + str(n)] +
         [f"execute if score @s xmas_rng matches {i + 1} run pokegiveother @s {sp} natal level=10" for i, sp in enumerate(base_species)])
    p.fn("presente/natal_shiny", ["execute store result score @s xmas_rng run random value 1.." + str(n)] +
         [f"execute if score @s xmas_rng matches {i + 1} run pokegiveother @s {sp} natal shiny=yes level=15" for i, sp in enumerate(base_species)])
    return p


# --------------------------------------------------------------------------- Natal-Spawns
def gerar_spawns(species, modpack, cob_jar, encerrado):
    p = Pack()
    desc = ("Evento de Natal - spawns natalinos ENCERRADOS" if encerrado
            else f"Evento de Natal - spawns natalinos ({int(FATOR_SPAWN * 100)}% do normal)")
    p.add("pack.mcmeta", {"pack": {"pack_format": DATA_FORMAT, "description": desc}})
    fontes = [zipfile.ZipFile(cob_jar), zipfile.ZipFile(modpack / "datapacks/COBBLEVERSE-DP-v33.zip")]
    arquivos = {}
    for z in fontes:   # o datapack do Cobbleverse tem prioridade (sobrescreve o do Cobblemon)
        for n in z.namelist():
            m = re.match(r"data/cobblemon/spawn_pool_world/(\d+_[a-z0-9_-]+)\.json$", n)
            if m:
                arquivos[m.group(1)] = (z, n)
    sset = set(species)
    total, por_esp = 0, {}
    for nome, (z, n) in sorted(arquivos.items()):
        try:
            j = json.loads(z.read(n))
        except Exception:
            continue
        if not j.get("enabled", True):
            continue
        novos = []
        for s in j.get("spawns", []):
            if s.get("type", "pokemon") != "pokemon":
                continue
            toks = str(s.get("pokemon", "")).split()
            if not toks or toks[0].lower() not in sset or "natal" in toks:
                continue
            ns = json.loads(json.dumps(s))
            ns["id"] = f"{s.get('id', toks[0])}-natal"
            ns["pokemon"] = " ".join(toks + ["natal"])
            if "weight" in ns:
                ns["weight"] = round(float(ns["weight"]) * FATOR_SPAWN, 4)
            novos.append(ns)
            por_esp[toks[0].lower()] = por_esp.get(toks[0].lower(), 0) + 1
        if novos:
            total += len(novos)
            p.add(f"data/cobblemon/spawn_pool_world/natal_{nome}.json", {
                "enabled": not encerrado, "neededInstalledMods": [], "neededUninstalledMods": [], "spawns": novos})
    sem = sorted(sset - set(por_esp))
    return p, total, por_esp, sem


# --------------------------------------------------------------------------- Resource pack
def textura_presente():
    """Presente 16x16 desenhado do zero: caixa vermelha, fita e laço dourados."""
    R, Rd, Rl = (196, 28, 44), (130, 14, 28), (232, 78, 88)
    G, Gd, Gl = (240, 196, 60), (178, 128, 24), (255, 238, 150)
    O = (40, 16, 20)
    img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    px = img.load()
    for y in range(6, 15):              # caixa
        for x in range(2, 14):
            c = R
            if x == 2 or y == 14:
                c = Rd
            elif x == 13:
                c = Rd
            elif y == 6 or x == 3:
                c = Rl
            px[x, y] = c
    for y in range(5, 8):               # tampa
        for x in range(1, 15):
            px[x, y] = Rl if y == 5 else (R if y == 6 else Rd)
    for y in range(5, 15):              # fita vertical
        for x in (7, 8):
            px[x, y] = Gl if x == 7 else G
    for x in range(1, 15):              # fita horizontal da tampa
        px[x, 6] = G if px[x, 6] != Gl else Gl
    for (x, y) in [(5, 2), (6, 3), (5, 3), (4, 3), (6, 4), (7, 4), (10, 2), (9, 3), (10, 3), (11, 3), (9, 4), (8, 4)]:
        px[x, y] = G                     # laço
    for (x, y) in [(5, 2), (10, 2), (4, 3), (11, 3)]:
        px[x, y] = Gl
    for (x, y) in [(6, 4), (9, 4)]:
        px[x, y] = Gd
    # contorno
    src = img.copy()
    sp = src.load()
    for y in range(16):
        for x in range(16):
            if sp[x, y][3] == 0 and any(0 <= x + dx < 16 and 0 <= y + dy < 16 and sp[x + dx, y + dy][3] > 0
                                        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                px[x, y] = O
    return img


def gerar_rp(skins_dir):
    p = Pack()
    p.add("pack.mcmeta", {"pack": {"pack_format": RP_FORMAT, "supported_formats": {"min_inclusive": 34, "max_inclusive": 34},
                                   "description": "Evento de Natal - skins natalinas"}})
    for f in sorted(skins_dir.rglob("*")):
        rel = f.relative_to(skins_dir).as_posix()
        if f.is_file() and rel.startswith("assets/"):
            p.add(rel, f.read_bytes())
    p.add("CREDITOS.txt", (skins_dir / "CREDITOS.txt").read_bytes())
    for lang, tr in SPAWN_NOTIFICATION_LANG.items():
        p.add(f"assets/spawn_notification/lang/{lang}.json", tr)
    buf = io.BytesIO()
    textura_presente().save(buf, "PNG")
    p.add("assets/xmas/textures/item/presente.png", buf.getvalue())
    p.add("assets/xmas/models/item/presente.json", {"parent": "minecraft:item/generated",
                                                     "textures": {"layer0": "xmas:item/presente"}})
    p.add("assets/minecraft/models/item/paper.json", {
        "parent": "minecraft:item/generated", "textures": {"layer0": "minecraft:item/paper"},
        "overrides": [{"predicate": {"custom_model_data": MODEL_PRESENTE}, "model": "xmas:item/presente"}]})
    return p


_SN_EN = {
    "spawn_notification.notification.spawned": "The %1$s%2$s spawned%3$s!",
    "spawn_notification.notification.fished": "The %1$s%2$s was fished up%3$s!",
    "spawn_notification.notification.snacked": "The %1$s%2$s found a snack%3$s!",
    "spawn_notification.notification.captured": "The %1$s%2$s was captured%3$s!",
    "spawn_notification.notification.fainted": "The %1$s%2$s was knocked out%3$s!",
    "spawn_notification.notification.died": "The %1$s%2$s was slain%3$s!",
    "spawn_notification.notification.despawned": "The %1$s%2$s despawned%3$s!",
    "spawn_notification.notification.resurrected": "The %1$s%2$s was resurrected%3$s!",
    "spawn_notification.notification.hatched": "The %1$s%2$s was hatched%3$s!",
    "spawn_notification.labels.legendary": "§dLegendary§r",
    "spawn_notification.labels.mythical": "§bMythical§r",
    "spawn_notification.labels.ultra_beast": "§cUltra Beast§r",
    "spawn_notification.labels.paradox": "§aParadox§r",
    "spawn_notification.alpha": "§eAlpha§r",
    "spawn_notification.shiny": "§6Shiny§r",
    "spawn_notification.max_ivs": "§9Max IV§r",
    "spawn_notification.segments.biome": "in a %1$s biome",
    "spawn_notification.segments.coordinates": "at %1$s",
    "spawn_notification.segments.dimension": "in %1$s",
    "spawn_notification.segments.player": "by %1$s",
    "spawn_notification.parts.coords": "%1$s, %2$s, %3$s",
    "spawn_notification.parts.player.unknown": "someone",
    "dimension.minecraft.overworld": "the Overworld",
    "dimension.minecraft.the_nether": "the Nether",
    "dimension.minecraft.the_end": "The End",
}
_SN_PT = {
    "spawn_notification.notification.spawned": "%1$s%2$s apareceu%3$s!",
    "spawn_notification.notification.fished": "%1$s%2$s foi pescado%3$s!",
    "spawn_notification.notification.snacked": "%1$s%2$s achou um petisco%3$s!",
    "spawn_notification.notification.captured": "%1$s%2$s foi capturado%3$s!",
    "spawn_notification.notification.fainted": "%1$s%2$s foi nocauteado%3$s!",
    "spawn_notification.notification.died": "%1$s%2$s foi derrotado%3$s!",
    "spawn_notification.notification.despawned": "%1$s%2$s sumiu%3$s!",
    "spawn_notification.notification.resurrected": "%1$s%2$s foi ressuscitado%3$s!",
    "spawn_notification.notification.hatched": "%1$s%2$s nasceu%3$s!",
    "spawn_notification.labels.legendary": "§dLendário§r",
    "spawn_notification.labels.mythical": "§bMítico§r",
    "spawn_notification.labels.ultra_beast": "§cUltracriatura§r",
    "spawn_notification.labels.paradox": "§aParadoxo§r",
    "spawn_notification.alpha": "§eAlfa§r",
    "spawn_notification.shiny": "§6Shiny§r",
    "spawn_notification.max_ivs": "§9IV Máximo§r",
    "spawn_notification.segments.biome": "no bioma %1$s",
    "spawn_notification.segments.coordinates": "em %1$s",
    "spawn_notification.segments.dimension": "em %1$s",
    "spawn_notification.segments.player": "por %1$s",
    "spawn_notification.parts.coords": "%1$s, %2$s, %3$s",
    "spawn_notification.parts.player.unknown": "alguém",
    "dimension.minecraft.overworld": "Overworld",
    "dimension.minecraft.the_nether": "Nether",
    "dimension.minecraft.the_end": "The End",
}
SPAWN_NOTIFICATION_LANG = {"en_us": _SN_EN, "pt_br": _SN_PT}


# --------------------------------------------------------------------------- main
def main():
    sys.stdout.reconfigure(encoding="utf-8")
    modpack, skins, jar = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    encerrado = "--encerrado" in sys.argv
    manifest = json.loads((skins.parent / "manifest.json").read_text("utf-8"))
    species = [m["id"] for m in manifest]
    # espécies "iniciais" (sem pré-evolução) para os prêmios aleatórios
    cz = zipfile.ZipFile(jar)
    base = []
    for n in cz.namelist():
        m = re.match(r"data/cobblemon/species/[^/]+/([^/]+)\.json$", n)
        if m and m.group(1) in species and not json.loads(cz.read(n)).get("preEvolution"):
            base.append(m.group(1))
    base.sort(key=species.index)

    if not encerrado:
        gerar_base(species, base, manifest).save(modpack / "datapacks/Natal-Base.zip")
        gerar_rp(skins).save(modpack / "config/cobbleverse/Natal-RP.zip")
    sp, total, por_esp, sem = gerar_spawns(species, modpack, jar, encerrado)
    sp.save(modpack / "datapacks/Natal-Spawns.zip")
    print(f"espécies com skin: {len(species)} | iniciais p/ prêmios aleatórios: {len(base)}")
    print(f"spawns natalinos: {total} entradas em {len(por_esp)} espécies ({'DESLIGADOS' if encerrado else f'{int(FATOR_SPAWN*100)}% do peso normal'})")
    print("sem spawn natural (só por evolução/prêmio):", ", ".join(sem))


if __name__ == "__main__":
    main()
