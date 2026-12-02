# Modpack do Servidor Cobbleverse

Base: **COBBLEVERSE** (Modrinth, Fabric 1.21.1) + mods extras do servidor.
A lista de mods fica neste repositório (formato packwiz). Cada `git push` dispara o GitHub Actions, que:

1. publica o pack no **GitHub Pages**: Prism/MultiMC/forks atualizam sozinhos ao abrir o jogo;
2. envia os mods para o **servidor da Enxadahost** via SFTP (mods removidos aqui somem do servidor também);
3. gera um **.mrpack** nos *Releases* para quem usa o Modrinth App.

## Mexendo nos mods (você, admin)

```powershell
python tools/pack.py add another-furniture        # slug ou link do Modrinth
python tools/pack.py remove fallingtree
python tools/pack.py list
python tools/pack.py import latest                # atualizar a base Cobbleverse (mantém os extras)
git add -A; git commit -m "adiciona X"; git push  # pronto, tudo atualiza
```

Depois do push, **reinicie o servidor** no painel da Enxadahost.
Mods do CurseForge que não existem no Modrinth não entram automaticamente: prefira mods do Modrinth.

## Configuração única

1. Crie o repositório no GitHub (público, para o Pages ser grátis), troque `USUARIO/REPOSITORIO`
   em `tools/config.json`, rode `python tools/pack.py import latest` e faça push.
   Depois rode `python tools/pack.py upload-big` uma vez: envia a trilha sonora (171 MB, grande demais
   para o git) para o Release `assets`. Repita sempre que o `import` avisar de um "arquivo grande".
2. **Settings → Pages → Source: GitHub Actions**.
3. **Settings → Secrets and variables → Actions**, crie:
   - `SFTP_HOST` = `enx-cirion-111.enx.host`
   - `SFTP_PORT` = `2022`
   - `SFTP_USER` = seu usuário SFTP do painel
   - `SFTP_PASS` = sua senha do painel
4. No `server.properties`, deixe `online-mode=false` para jogadores piratas entrarem.
   Recomendado: um mod de login (ex.: EasyAuth) para ninguém entrar com o nick de outro jogador.

## Para os jogadores

### Prism Launcher (recomendado, atualiza sozinho), original ou pirata
1. Crie uma instância **Fabric 1.21.1** (versão do loader em `pack.toml`).
2. Baixe [packwiz-installer-bootstrap.jar](https://github.com/packwiz/packwiz-installer-bootstrap/releases) e coloque na pasta `.minecraft` da instância.
3. Instância → Editar → Configurações → **Comandos personalizados** → *Comando pré-lançamento*:
   ```
   "$INST_JAVA" -jar packwiz-installer-bootstrap.jar https://SEU-USUARIO.github.io/SEU-REPO/pack.toml
   ```
4. Ao abrir o jogo, ele baixa e atualiza tudo sozinho.

Pirata: o Prism exige uma conta Microsoft para liberar contas offline. Use um fork que permite offline direto
(as instruções acima valem igual).

### Modrinth App
Baixe o `.mrpack` mais recente em **Releases** e importe (File → Add instance → From file).
A cada atualização é preciso importar de novo: o Modrinth App não se atualiza sozinho a partir de um link.

### CurseForge App (conta original)
1. Baixe: https://github.com/MarcosMartins2003/cobbleverse-modpack/releases/latest/download/Cobbleverse-Servidor-CurseForge.zip (~1 GB)
2. CurseForge → Minecraft → **Create Custom Profile** → link **"import"** → escolha o zip.
3. A cada atualização do servidor: apague o perfil antigo (ou importe por cima) e repita.
   O CurseForge não atualiza sozinho a partir de um link: quem quer atualização automática usa o Prism.
