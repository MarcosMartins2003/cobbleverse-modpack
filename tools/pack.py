#!/usr/bin/env python3
"""Gerenciador do modpack (formato packwiz) sem precisar do binário packwiz.

Uso (rode na raiz do repositório):
  python tools/pack.py import <arquivo.mrpack | versao-cobbleverse | latest>
  python tools/pack.py add <slug-ou-link-modrinth> [...]
  python tools/pack.py remove <slug-ou-nome-do-arquivo> [...]
  python tools/pack.py list
  python tools/pack.py refresh            # recalcula index.toml / pack.toml
  python tools/pack.py export-mrpack <saida.mrpack>
  python tools/pack.py export-curseforge <saida.zip>   # perfil p/ CurseForge App
  python tools/pack.py export-prism <saida.zip>        # instância pronta p/ Prism
  python tools/pack.py install-server <pasta>   # usado pelo GitHub Actions
  python tools/pack.py upload-big         # envia arquivos >90 MB ao Release "assets"
"""
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tomllib
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODS = ROOT / "mods"
UA = {"User-Agent": "cobbleverse-pack-tool/1.0"}
API = "https://api.modrinth.com/v2"
# Pastas/arquivos da raiz que NÃO fazem parte do modpack
IGNORE_TOP = {".git", ".cache", ".github", "tools", "dist", "README.md", "pack.toml",
              "index.toml", ".gitignore", ".gitattributes", "client-only.txt",
              "bigfiles", "a", "site", "evento-natal", ".playwright-mcp", "ChristmasPokemon.zip"}
CLIENT_ONLY_LIST = ROOT / "client-only.txt"
# pastas que nunca vão para o servidor
SERVER_SKIP = {"resourcepacks", "shaderpacks", "licenses"}
# arquivos maiores que isso não cabem no git -> vão para o Release "assets" do GitHub
BIG = 90 * 1024 * 1024
BIGDIR = ROOT / "bigfiles"
CONFIG = json.loads((ROOT / "tools" / "config.json").read_text("utf-8"))


# ---------------------------------------------------------------- utilidades
CACHE = ROOT / ".cache"


def download(url):
    """Baixa um arquivo usando cache local em .cache/ (evita baixar 2x no Actions)."""
    CACHE.mkdir(exist_ok=True)
    c = CACHE / sha(url.encode(), "sha1")
    if c.exists():
        return c.read_bytes()
    data = http(url, raw=True)
    c.write_bytes(data)
    return data


def http(url, raw=False):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read()
    return data if raw else json.loads(data)


def sha(data, algo):
    return hashlib.new(algo, data).hexdigest()


def toml_str(s):
    return json.dumps(s, ensure_ascii=False)


def load_pack():
    return tomllib.loads((ROOT / "pack.toml").read_text("utf-8"))


def versions():
    v = load_pack()["versions"]
    return v["minecraft"], "fabric"


def slugify(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def write_metafile(name, filename, side, url, sha512, sha1=None,
                   project_id=None, version_id=None):
    lines = [f"name = {toml_str(name)}", f"filename = {toml_str(filename)}",
             f"side = {toml_str(side)}", "", "[download]",
             f"url = {toml_str(url)}", 'hash-format = "sha512"',
             f"hash = {toml_str(sha512)}"]
    if project_id and version_id:
        lines += ["", "[update]", "[update.modrinth]",
                  f"mod-id = {toml_str(project_id)}",
                  f"version = {toml_str(version_id)}"]
    MODS.mkdir(exist_ok=True)
    path = MODS / f"{slugify(name)}.pw.toml"
    path.write_text("\n".join(lines) + "\n", "utf-8", newline="\n")
    return path


def read_metafiles(folder=None):
    out = []
    for p in sorted(ROOT.rglob("*.pw.toml")):
        if p.relative_to(ROOT).parts[0] in IGNORE_TOP:
            continue
        d = tomllib.loads(p.read_text("utf-8"))
        d["_path"] = p
        out.append(d)
    return out


def side_from_env(env):
    if not env:
        return "both"
    c, s = env.get("client"), env.get("server")
    if s == "unsupported":
        return "client"
    if c == "unsupported":
        return "server"
    return "both"


def client_only_files():
    if not CLIENT_ONLY_LIST.exists():
        return set()
    return {l.strip() for l in CLIENT_ONLY_LIST.read_text("utf-8").splitlines()
            if l.strip() and not l.startswith("#")}


# ---------------------------------------------------------------- refresh
def apply_side_overrides():
    """Força o 'side' de mods listados em tools/config.json -> forcar_side.
    Ex.: o Cobbleverse marca athena/fusion como só-cliente, mas CobbleFurnies e
    Rechiseled precisam delas no servidor."""
    rules = CONFIG.get("forcar_side", {})
    for d in read_metafiles():
        for prefix, side in rules.items():
            if d["filename"].lower().startswith(prefix.lower()) and d.get("side") != side:
                p = d["_path"]
                txt = re.sub(r'^side = "[^"]*"', f'side = "{side}"',
                             p.read_text("utf-8"), count=1, flags=re.M)
                p.write_text(txt, "utf-8", newline="\n")
                print(f"  side de {d['filename']} -> {side} (forcar_side)")


def refresh():
    apply_side_overrides()
    entries = []
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT).as_posix()
        if rel.split("/")[0] in IGNORE_TOP:
            continue
        h = sha(p.read_bytes(), "sha256")
        entries.append((rel, h, p.name.endswith(".pw.toml")))
    lines = ['hash-format = "sha256"', ""]
    for rel, h, meta in entries:
        lines += ["[[files]]", f"file = {toml_str(rel)}", f"hash = {toml_str(h)}"]
        if meta:
            lines.append("metafile = true")
        lines.append("")
    idx = "\n".join(lines)
    (ROOT / "index.toml").write_text(idx, "utf-8", newline="\n")
    pack_txt = (ROOT / "pack.toml").read_text("utf-8")
    pack_txt = re.sub(r'(\[index\][^\[]*?hash = )"[^"]*"',
                      lambda m: m.group(1) + toml_str(sha(idx.encode(), "sha256")),
                      pack_txt, flags=re.S)
    (ROOT / "pack.toml").write_text(pack_txt, "utf-8", newline="\n")
    print(f"index.toml atualizado ({len(entries)} arquivos).")


# ---------------------------------------------------------------- arquivos grandes
def asset_name(filename):
    return re.sub(r"[^A-Za-z0-9._-]", "_", filename)


def add_big_file(rel, data):
    """Guarda o arquivo em bigfiles/ (fora do git) e cria um metafile apontando
    para o Release 'assets' do GitHub. Envie com: python tools/pack.py upload-big"""
    folder, fname = rel.rsplit("/", 1) if "/" in rel else ("", rel)
    BIGDIR.mkdir(exist_ok=True)
    (BIGDIR / asset_name(fname)).write_bytes(data)
    url = CONFIG["assets_base_url"].rstrip("/") + "/" + asset_name(fname)
    side = "client" if folder in ("resourcepacks", "shaderpacks") else "both"
    meta = write_metafile(re.sub(r"\.(jar|zip)$", "", fname), fname, side, url,
                          sha(data, "sha512"))
    dest = ROOT / (folder or ".") / meta.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest != meta:
        shutil.move(meta, dest)
    print(f"  arquivo grande ({len(data)//2**20} MB) -> Release: {rel}")


def cmd_upload_big():
    import subprocess
    files = [str(p) for p in BIGDIR.glob("*")]
    if not files:
        return print("Nenhum arquivo grande.")
    subprocess.run(["gh", "release", "view", "assets"], capture_output=True).returncode == 0 or         subprocess.run(["gh", "release", "create", "assets", "--title", "Arquivos grandes do pack",
                        "--notes", "Não apague: o modpack baixa estes arquivos daqui."], check=True)
    subprocess.run(["gh", "release", "upload", "assets", "--clobber", *files], check=True)
    print("Enviados:", len(files))


# ---------------------------------------------------------------- import
def cmd_import(src):
    if src.endswith(".mrpack") and Path(src).exists():
        data = Path(src).read_bytes()
    else:
        vs = http(f"{API}/project/cobbleverse/version")
        v = vs[0] if src == "latest" else next(x for x in vs if x["version_number"] == src)
        url = next(f["url"] for f in v["files"] if f["filename"].endswith(".mrpack"))
        print("Baixando", v["version_number"], url)
        data = http(url, raw=True)
    z = zipfile.ZipFile(io.BytesIO(data))
    idx = json.loads(z.read("modrinth.index.json"))

    # remove mods antigos importados (mantém os adicionados manualmente: marcados com 'extra')
    extras = {p.name for p in MODS.glob("*.pw.toml")} if MODS.exists() else set()
    extras_keep = set()
    for name in extras:
        if "# extra" in (MODS / name).read_text("utf-8"):
            extras_keep.add(name)
        else:
            (MODS / name).unlink()

    client_only = []
    for f in idx["files"]:
        path = f["path"]
        fname = path.split("/")[-1]
        url = f["downloads"][0]
        m = re.search(r"/data/([^/]+)/versions/([^/]+)/", url)
        pid, vid = (m.group(1), m.group(2)) if m else (None, None)
        name = re.sub(r"\.(jar|zip)$", "", fname)
        side = side_from_env(f.get("env"))
        folder = path.rsplit("/", 1)[0] if "/" in path else ""
        meta = write_metafile(name, fname, side, url, f["hashes"]["sha512"],
                              project_id=pid, version_id=vid)
        if folder and folder != "mods":
            dest = ROOT / folder / meta.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(meta, dest)

    for n in z.namelist():
        if n.endswith("/"):
            continue
        for prefix in ("overrides/", "server-overrides/", "client-overrides/"):
            if n.startswith(prefix):
                rel = n[len(prefix):]
                if rel.split("/")[0] in IGNORE_TOP:
                    continue
                data = z.read(n)
                if len(data) > BIG:
                    add_big_file(rel, data)
                    continue
                out = ROOT / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(data)
                if prefix == "client-overrides/":
                    client_only.append(rel)
    CLIENT_ONLY_LIST.write_text(
        "# arquivos que vão só para o cliente (não sobem para o servidor)\n"
        + "\n".join(sorted(client_only)) + "\n", "utf-8", newline="\n")

    pack = (ROOT / "pack.toml")
    deps = idx["dependencies"]
    old = pack.read_text("utf-8") if pack.exists() else ""
    name = re.search(r'name = "([^"]*)"', old)
    pack.write_text(
        f'name = {toml_str(name.group(1) if name else "Cobbleverse Server")}\n'
        f'author = ""\n'
        f'version = {toml_str(idx["versionId"])}\n'
        'pack-format = "packwiz:1.1.0"\n\n'
        '[index]\nfile = "index.toml"\nhash-format = "sha256"\nhash = ""\n\n'
        f'[versions]\nfabric = {toml_str(deps["fabric-loader"])}\n'
        f'minecraft = {toml_str(deps["minecraft"])}\n', "utf-8", newline="\n")
    print(f"Importado {idx['name']} {idx['versionId']}: {len(idx['files'])} arquivos.")
    if extras_keep:
        print("Mods extras mantidos:", ", ".join(sorted(extras_keep)))
    refresh()


# ---------------------------------------------------------------- add/remove
def installed_project_ids():
    ids = {}
    for d in read_metafiles():
        pid = d.get("update", {}).get("modrinth", {}).get("mod-id")
        if pid:
            ids[pid] = d["_path"]
    return ids


def add_project(ref, have, depth=0):
    slug = ref.rstrip("/").split("/")[-1]
    proj = http(f"{API}/project/{slug}")
    if proj["id"] in have:
        print("  " * depth + f"= {proj['title']} já está no pack ({have[proj['id']].name})")
        return
    mc, loader = versions()
    q = urllib.parse.urlencode({"loaders": json.dumps([loader]),
                                "game_versions": json.dumps([mc])})
    vs = http(f"{API}/project/{proj['id']}/version?{q}")
    if not vs:
        sys.exit(f"ERRO: {proj['title']} não tem versão {loader} {mc}.")
    v = next((x for x in vs if x["version_type"] == "release"), vs[0])
    f = next((x for x in v["files"] if x["primary"]), v["files"][0])
    side = ("client" if proj["server_side"] == "unsupported" else
            "server" if proj["client_side"] == "unsupported" else "both")
    folder = {"resourcepack": "resourcepacks", "shader": "shaderpacks"}.get(
        proj["project_type"], "mods")
    p = write_metafile(proj["title"], f["filename"], side, f["url"],
                       f["hashes"]["sha512"], project_id=proj["id"], version_id=v["id"])
    if folder != "mods":
        dest = ROOT / folder / p.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(p, dest)
        p = dest
    with p.open("a", encoding="utf-8") as fh:
        fh.write("# extra (adicionado manualmente, mantido ao reimportar o Cobbleverse)\n")
    have[proj["id"]] = p
    print("  " * depth + f"+ {proj['title']} {v['version_number']} [{side}]")
    for dep in v["dependencies"]:
        if dep["dependency_type"] == "required" and dep.get("project_id"):
            add_project(dep["project_id"], have, depth + 1)


def cmd_add(refs):
    have = installed_project_ids()
    for r in refs:
        add_project(r, have)
    refresh()


def cmd_remove(refs):
    for r in refs:
        key = r.rstrip("/").split("/")[-1].lower()
        pid = None
        try:
            pid = http(f"{API}/project/{key}")["id"]
        except Exception:
            pass
        hit = [d for d in read_metafiles()
               if d.get("update", {}).get("modrinth", {}).get("mod-id") == pid
               or key in d["_path"].name.lower() or key in d["filename"].lower()]
        if not hit:
            print("Nada encontrado para", r)
        for d in hit:
            d["_path"].unlink()
            print("- removido", d["filename"])
    refresh()


def cmd_list():
    for d in read_metafiles():
        tag = " (extra)" if "# extra" in d["_path"].read_text("utf-8") else ""
        print(f"[{d['side']:6}] {d['filename']}{tag}")


# ---------------------------------------------------------------- export / server
def pack_files():
    """(rel_path, bytes|None, metadata dict|None) para cada arquivo do pack."""
    for d in read_metafiles():
        rel = d["_path"].relative_to(ROOT).parent.as_posix()
        yield f"{rel}/{d['filename']}", None, d
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT).as_posix()
        if p.is_file() and rel.split("/")[0] not in IGNORE_TOP and not p.name.endswith(".pw.toml"):
            yield rel, p.read_bytes(), None


def cmd_export(out):
    pk = load_pack()
    client_only = client_only_files()
    files = []
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, data, d in pack_files():
            if d:
                raw = download(d["download"]["url"])
                env = {"both": ("required", "required"), "client": ("required", "unsupported"),
                       "server": ("unsupported", "required")}[d.get("side", "both")]
                files.append({"path": rel, "hashes": {"sha1": sha(raw, "sha1"),
                              "sha512": d["download"]["hash"]},
                              "env": {"client": env[0], "server": env[1]},
                              "downloads": [d["download"]["url"]], "fileSize": len(raw)})
            else:
                z.writestr(("client-overrides/" if rel in client_only else "overrides/") + rel, data)
        z.writestr("modrinth.index.json", json.dumps({
            "formatVersion": 1, "game": "minecraft", "versionId": pk["version"],
            "name": pk["name"], "files": files,
            "dependencies": {"minecraft": pk["versions"]["minecraft"],
                             "fabric-loader": pk["versions"]["fabric"]}}, indent=1))
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_bytes(buf.getvalue())
    print("Gerado", out)


def cmd_export_curseforge(out):
    """Perfil para o CurseForge App: todos os arquivos do cliente vão dentro do zip
    (overrides), porque muitos mods do pack só existem no Modrinth."""
    pk = load_pack()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, data, d in pack_files():
            if d:
                if d.get("side") == "server":
                    continue
                raw = download(d["download"]["url"])
                if sha(raw, "sha512") != d["download"]["hash"]:
                    sys.exit(f"Hash inválido: {d['filename']}")
                z.writestr("overrides/" + rel, raw, compress_type=zipfile.ZIP_STORED)
            else:
                z.writestr("overrides/" + rel, data)
        z.writestr("manifest.json", json.dumps({
            "minecraft": {"version": pk["versions"]["minecraft"],
                          "modLoaders": [{"id": "fabric-" + pk["versions"]["fabric"],
                                          "primary": True}]},
            "manifestType": "minecraftModpack", "manifestVersion": 1,
            "name": pk["name"], "version": pk["version"], "author": pk.get("author", ""),
            "files": [], "overrides": "overrides"}, indent=2))
    print("Gerado", out)


BOOTSTRAP = ("https://github.com/packwiz/packwiz-installer-bootstrap/releases/download/"
             "v0.0.3/packwiz-installer-bootstrap.jar")


def cmd_export_prism(out):
    """Instância pronta para Prism/Freesm/forks: importa pelo link e atualiza sozinha."""
    pk = load_pack()
    url = CONFIG["pages_url"].rstrip("/") + "/pack.toml"
    cfg = "\n".join([
        "[General]", "ConfigVersion=1.2", "InstanceType=OneSix",
        f"name={pk['name']}", "iconKey=default",
        "OverrideCommands=true",
        # valor inteiro entre aspas com \" dentro: o leitor INI do Prism come aspas soltas e o espaço
        f'PreLaunchCommand="\\"$INST_JAVA\\" -jar packwiz-installer-bootstrap.jar {url}"',
        "OverrideMemory=true", "MinMemAlloc=2048", "MaxMemAlloc=6144", ""])
    mmc = {"formatVersion": 1, "components": [
        {"uid": "net.minecraft", "version": pk["versions"]["minecraft"], "important": True},
        {"uid": "net.fabricmc.intermediary", "version": pk["versions"]["minecraft"],
         "dependencyOnly": True},
        {"uid": "net.fabricmc.fabric-loader", "version": pk["versions"]["fabric"]}]}
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("instance.cfg", cfg)
        z.writestr("mmc-pack.json", json.dumps(mmc, indent=2))
        z.writestr(".minecraft/packwiz-installer-bootstrap.jar", download(BOOTSTRAP))
    print("Gerado", out)


def cmd_install_server(dest):
    dest = Path(dest)
    client_only = client_only_files()
    for rel, data, d in pack_files():
        if rel.split("/")[0] in SERVER_SKIP or "/" not in rel:
            continue
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        if d:
            if d.get("side") == "client":
                continue
            raw = download(d["download"]["url"])
            if sha(raw, "sha512") != d["download"]["hash"]:
                sys.exit(f"Hash inválido: {d['filename']}")
            out.write_bytes(raw)
        elif rel not in client_only:
            out.write_bytes(data)
    print("Arquivos do servidor prontos em", dest)


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    cmd, args = a[0], a[1:]
    {"import": lambda: cmd_import(args[0] if args else "latest"),
     "add": lambda: cmd_add(args), "remove": lambda: cmd_remove(args),
     "list": cmd_list, "refresh": refresh,
     "export-mrpack": lambda: cmd_export(args[0]),
     "install-server": lambda: cmd_install_server(args[0]),
     "upload-big": cmd_upload_big,
     "export-curseforge": lambda: cmd_export_curseforge(args[0]),
     "export-prism": lambda: cmd_export_prism(args[0])}.get(cmd, lambda: sys.exit(__doc__))()


if __name__ == "__main__":
    main()
