#!/usr/bin/env python3
"""Imagem do calendário de Natal para divulgar no Discord (lê os prêmios do gerar_evento.py)."""
import datetime as dt
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).parent))
from gerar_evento import BONUS, CALENDARIO, TITULO_DIA  # noqa: E402

F = "C:/Windows/Fonts/"
def font(n, s): return ImageFont.truetype(F + n, s)

TIT, SUB, NUM, TXT, SMALL = font("seguibl.ttf", 64), font("seguisb.ttf", 28), font("seguibl.ttf", 44), font("seguisb.ttf", 20), font("segoeui.ttf", 18)
BG1, BG2 = (14, 44, 34), (6, 22, 18)
CELL, CELL_SHINY, CELL_NATAL = (24, 70, 52), (70, 52, 14), (110, 18, 30)
GOLD, RED, WHITE, CREAM, MUTED = (245, 200, 80), (226, 52, 62), (255, 255, 255), (240, 232, 214), (170, 200, 185)
SEMANA = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]

W, H = 1680, 1540
COLS, ROWS, PAD, GAP = 6, 5, 60, 14
TOP = 250
CW = (W - 2 * PAD - (COLS - 1) * GAP) // COLS
CH = 196


def wrap(d, text, f, maxw):
    linhas, atual = [], ""
    for w in text.split(" "):
        t = (atual + " " + w).strip()
        if d.textlength(t, font=f) <= maxw:
            atual = t
        else:
            linhas.append(atual); atual = w
    linhas.append(atual)
    return linhas


def main(out):
    img = Image.new("RGB", (W, H), BG2)
    d = ImageDraw.Draw(img)
    for y in range(H):   # degradê
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(BG1[i] * (1 - t) + BG2[i] * t) for i in range(3)))
    neve = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    nd = ImageDraw.Draw(neve)
    rnd = random.Random(25)
    for _ in range(260):
        x, y, r = rnd.randint(0, W), rnd.randint(0, H), rnd.choice([1, 1, 2, 2, 3])
        nd.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, rnd.randint(40, 130)))
    img.paste(neve, (0, 0), neve)
    d = ImageDraw.Draw(img)

    # faixa listrada no topo
    for x in range(-40, W + 40, 40):
        d.polygon([(x, 0), (x + 20, 0), (x + 4, 14), (x - 16, 14)], fill=RED)
    d.rectangle([0, 14, W, 16], fill=GOLD)

    d.text((W // 2, 92), "Calendário de Natal", font=TIT, fill=GOLD, anchor="mm")
    d.text((W // 2, 150), "Evento de 02/12 a 30/12  •  entre todo dia e o prêmio cai direto no inventário",
           font=SUB, fill=CREAM, anchor="mm")
    d.text((W // 2, 196), "Dias 1 e 2 entregues juntos na abertura  •  dia perdido não volta  •  /trigger calendario mostra seus dias  •  Pokémon natalinos aparecendo na natureza",
           font=SMALL, fill=MUTED, anchor="mm")

    for dia, (desc, _) in CALENDARIO.items():
        i = dia - 1
        cx, cy = PAD + (i % COLS) * (CW + GAP), TOP + (i // COLS) * (CH + GAP)
        data = dt.date(2026, 12, dia)
        shiny = "SHINY" in desc
        cor = CELL_NATAL if dia == 25 else CELL_SHINY if shiny else CELL
        borda = RED if dia == 25 else GOLD if shiny or dia == 30 else (52, 110, 84)
        sombra = Image.new("RGBA", (CW + 30, CH + 30), (0, 0, 0, 0))
        ImageDraw.Draw(sombra).rounded_rectangle([15, 19, CW + 15, CH + 15], 16, fill=(0, 0, 0, 120))
        sombra = sombra.filter(ImageFilter.GaussianBlur(6))
        img.paste(sombra, (cx - 15, cy - 15), sombra)
        d.rounded_rectangle([cx, cy, cx + CW, cy + CH], 16, fill=cor, outline=borda, width=3 if shiny or dia in (25, 30) else 2)
        d.text((cx + 16, cy + 6), f"{dia:02d}", font=NUM, fill=GOLD if shiny or dia in (25, 30) else WHITE)
        d.text((cx + CW - 14, cy + 16), f"{data:%d/%m}", font=TXT, fill=CREAM, anchor="ra")
        d.text((cx + CW - 14, cy + 40), SEMANA[data.weekday()], font=SMALL, fill=MUTED, anchor="ra")
        tit = TITULO_DIA.get(dia)
        y = cy + 70
        if dia in (24, 25, 30) and tit:
            d.text((cx + 16, cy + 62), tit.upper(), font=SMALL, fill=GOLD if dia == 25 else (255, 120, 128))
            y = cy + 90
        partes = [p.strip().replace("(nv. ", "(nv. ") for p in desc.split("+")]
        for p in partes:
            for linha in wrap(d, p, TXT, CW - 26):
                cor_t = GOLD if "SHINY" in p else (255, 170, 175) if "Natal" in p else WHITE
                d.text((cx + 14, y), linha, font=TXT, fill=cor_t)
                y += 24

    # rodapé: bônus e legenda
    fy = TOP + ROWS * (CH + GAP) + 18
    d.rounded_rectangle([PAD, fy, W - PAD, fy + 172], 18, fill=(10, 32, 26), outline=GOLD, width=2)
    d.text((PAD + 28, fy + 20), "Bônus por dias pegos (entregues no dia 30)", font=SUB, fill=GOLD)
    bx = PAD + 28
    for minimo, desc, _ in BONUS:
        t = f"{minimo}+ dias: {desc}"
        d.text((bx, fy + 66), t, font=TXT, fill=GOLD if "SHINY" in desc else WHITE)
        bx += d.textlength(t, font=TXT) + 48
    d.text((PAD + 28, fy + 110), "Presente: segure o botão direito com ele na mão para abrir. Pode vir Pokémon de Natal (até shiny!), "
           "Master Ball,", font=SMALL, fill=CREAM)
    d.text((PAD + 28, fy + 134), "Ability Patch/Capsule, Rare Candy, Exp. Candy e Poké Balls.   "
           "Dourado = Pokémon SHINY   •   Rosa = Pokémon de Natal", font=SMALL, fill=CREAM)
    img.save(out, optimize=True)
    print("salvo", out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "calendario-natal.png")
