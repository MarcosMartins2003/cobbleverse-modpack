#!/usr/bin/env python3
"""Fim do Evento de Natal: desliga os spawns natalinos (datapacks/Natal-Spawns.zip).

Troca "enabled": true -> false em todos os spawn pools do pack. O arquivo continua com o
mesmo nome, então o SFTP (que nunca apaga nada fora de mods/) sobrescreve o do servidor.
Os Pokémon natalinos já capturados continuam com a skin (aspecto "natal" fica no Natal-Base).
Os spawns normais nunca foram alterados, então seguem iguais.
"""
import io
import json
import sys
import zipfile
from pathlib import Path

alvo = Path(sys.argv[1] if len(sys.argv) > 1 else "datapacks/Natal-Spawns.zip")
src = zipfile.ZipFile(io.BytesIO(alvo.read_bytes()))
buf = io.BytesIO()
n = 0
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
    for info in src.infolist():
        data = src.read(info)
        if info.filename == "pack.mcmeta":
            j = json.loads(data)
            j["pack"]["description"] = "Evento de Natal - spawns natalinos ENCERRADOS"
            data = json.dumps(j, indent=1, ensure_ascii=False).encode()
        elif info.filename.startswith("data/cobblemon/spawn_pool_world/"):
            j = json.loads(data)
            if j.get("enabled", True):
                n += 1
            j["enabled"] = False
            data = json.dumps(j, indent=1, ensure_ascii=False).encode()
        out.writestr(info, data)
alvo.write_bytes(buf.getvalue())
print(f"{n} arquivos de spawn natalino desligados em {alvo}")
