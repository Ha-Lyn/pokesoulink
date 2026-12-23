# Tutorial — Como Configurar a Conexão SoulLink e Acompanhar em Tempo Real

> **Idioma:** Português | [English](connection-and-monitoring-tutorial.md)

Este guia explica passo a passo como conectar **duas instâncias de Pokémon HeartGold** rodando a ROM do `pokesoulink` (PC A ↔ PC B) usando o **Mini Relay TCP** e o **RAM Mailbox Bridge**, além de mostrar como acompanhar os Pokémon e estados do parceiro em tempo real e validar a persistência local no save (`.sav` / `.dsv`).

---

## Visão Geral da Conexão

```mermaid
flowchart LR
    subgraph PCA["PC A"]
        EmuA["Emulador DS\n(ROM pokeheartgold.us.nds)"]
        MBoxA["RAM Mailbox\n(SLMBOX01 / 0x2060 B)"]
        BridgeA["bridge.py\n(--inspect / --state-file)"]
        SaveA[(".sav / .dsv\nExtraSaveChunk #6")]
        EmuA <--> MBoxA
        MBoxA <--> BridgeA
        EmuA <--> SaveA
    end

    Relay["relay_server.py\n(TCP :43383, por sala)"]

    subgraph PCB["PC B"]
        BridgeB["bridge.py\n(--inspect / --state-file)"]
        MBoxB["RAM Mailbox\n(SLMBOX01 / 0x2060 B)"]
        EmuB["Emulador DS\n(ROM pokeheartgold.us.nds)"]
        SaveB[(".sav / .dsv\nExtraSaveChunk #6")]
        BridgeB <--> MBoxB
        MBoxB <--> EmuB
        EmuB <--> SaveB
    end

    BridgeA <-->|TCP binário| Relay
    Relay <-->|TCP binário| BridgeB
```

Por baixo dos panos:
- A ROM mantém uma **RAM Mailbox (`SLMBOX01`)** de `0x2060` (8288) bytes na memória ARM9 e persiste o estado local + cache do parceiro nas páginas livres `47..49` da Flash de 512 KB (`ExtraSaveChunk #6`).
- O **`bridge.py`** lê/escreve os ring buffers da Mailbox no emulador e encaminha os frames binários via TCP para o **`relay_server.py`**.
- O **`relay_server.py`** agrupa os dois jogadores pelo mesmo código de sala (`--room`) e retransmite os pacotes entre eles.

---

## Pré-requisitos

1. **Python 3.10+** nas máquinas onde rodarão o relay e os bridges (**não exige `pip install`** — tudo usa apenas a biblioteca padrão do Python).
2. **ROM compilada** em ambas as máquinas: `build/heartgold.us/pokeheartgold.us.nds` (gerada com `make COMPARE=0`).
3. **Emulador Nintendo DS** em cada máquina:
   - **Linux:** `melonDS` ou `DeSmuME` (funciona direto via `/proc/<pid>/mem` ou via Lua + `mmap`).
   - **Windows / macOS:** `BizHawk` ou `DeSmuME` com suporte a scripts Lua (via `tools/soullink/emu_bridge.lua` + `--backend mmap`).
4. **Dois saves com `Trainer ID` distintos:**
   - O relay identifica cada jogador na sala pelo `trainerId` do save. Se PC A e PC B usarem a **mesma cópia idêntica de save** (mesmo `trainerId`), o relay tratará o segundo como reconexão do primeiro e desconectará o socket anterior. Para testar sozinho com 2 janelas, use dois saves diferentes (ou crie um New Game na segunda instância).

---

## Passo 1 — Subir o Mini Relay TCP

Escolha **uma máquina acessível pelos dois PCs** (mesma LAN, rede privada como **Tailscale** / **ZeroTier**, ou um servidor público) e execute:

```bash
python3 tools/soullink/relay_server.py --host 0.0.0.0 --port 43383
```

Opções disponíveis:

| Flag | Padrão | Descrição |
|---|---|---|
| `--host` | `0.0.0.0` | Endereço de bind do servidor TCP |
| `--port` | `43383` | Porta TCP de escuta |
| `--max-room-size` | `2` | Máximo de jogadores simultâneos por sala |
| `-v` / `--verbose` | desligado | Logs detalhados de conexões, salas e pacotes |

> **Qual configuração escolher:**
> - **Mesma rede local (LAN):** use o IP local da máquina do relay (ex.: `192.168.1.50:43383`). Nenhuma configuração extra.
> - **Hospedando você mesmo pela internet:** coloque os dois PCs na mesma rede privada **Tailscale** ou **ZeroTier** e use o IP virtual do host do relay. Não precisa abrir portas nem de certificado.
> - **Servidor público (VPS) ou porta aberta no roteador:** siga a seção abaixo. Nunca abra a porta para a internet sem definir `rooms`: por padrão, o relay aceita qualquer sala.

### Hospedar o relay em um servidor Linux público

Nenhum dos jogadores hospeda nada: os dois bridges se conectam ao servidor. Ele precisa de Python 3.11+ e systemd 247+ (Debian 12, Ubuntu 24.04 ou mais novo).

```bash
# A partir deste repositório: copie o relay (só precisa destes arquivos)
ssh root@VPS 'mkdir -p /opt/soullink /etc/soullink'
scp tools/soullink/{relay_server,config,protocol}.py root@VPS:/opt/soullink/
scp tools/soullink/soullink-relay.service root@VPS:/etc/systemd/system/

# Gere um código de sala aleatório (15 caracteres)
python3 -c "import secrets; print(secrets.token_urlsafe(11))"
```

No servidor, crie `/etc/soullink/soullink.toml`. O código da sala é a senha, então compartilhe apenas com o seu parceiro:

```toml
[relay]
rooms = ["SEU_CODIGO_DE_SALA"]
```

Depois, no servidor:

```bash
chmod 600 /etc/soullink/soullink.toml
ufw allow 43383/tcp
systemctl daemon-reload
systemctl enable --now soullink-relay
journalctl -u soullink-relay -f
```

Os dois jogadores conectam com `--relay <IP_DA_VPS>:43383 --room=SEU_CODIGO_DE_SALA` (mantenha o `=`: um código gerado pode começar com `-`). A saída do bridge no terminal e o JSON do `--state-file` podem conter o código da sala: esconda-os em lives.

#### Opcional: criptografar com TLS

Sem certificado tudo funciona, mas o tráfego (incluindo o código da sala) passa pela internet sem criptografia. Se você tem um domínio apontando para o servidor:

1. Emita um certificado, ex.: `certbot certonly --standalone -d soullink.example.com` (a porta 80 precisa estar acessível).
2. Descomente as duas linhas `LoadCredential` do arquivo de serviço, com o seu domínio, e adicione em `[relay]` no TOML:

   ```toml
   tls_cert = "/run/credentials/soullink-relay.service/cert.pem"
   tls_key = "/run/credentials/soullink-relay.service/key.pem"
   ```

3. Rode `systemctl daemon-reload && systemctl restart soullink-relay`. O relay só lê o certificado ao iniciar, então salve um hook que o reinicia nas renovações (isto renova uma vez agora e guarda o hook):

   ```bash
   certbot renew --force-renewal --deploy-hook "systemctl restart soullink-relay"
   ```

4. Os dois jogadores passam a usar `--relay tls://soullink.example.com:43383`. Um relay com TLS ligado não aceita mais conexões `host:porta` sem criptografia.

Sem domínio, um certificado autoassinado também funciona se cada jogador apontar a variável de ambiente `SSL_CERT_FILE` para uma cópia do certificado, e se ele listar o endereço do servidor em `subjectAltName`.

---

## Passo 2 — Conectar PC A e PC B ao Relay

Escolha o **código da sala** (até **15 caracteres ASCII**, sem espaços/NUL — ex.: `johto-duo`). Ambos os jogadores devem usar exatamente o mesmo `--room`.

### Modo A — Linux direto na memória do emulador (`--backend procmem`)

Ideal para **melonDS** ou **DeSmuME** no Linux sem precisar carregar script Lua.

1. Abra a ROM `pokeheartgold.us.nds` no emulador (melonDS ou DeSmuME) e carregue o save.
2. Em um terminal, rode o bridge apontando para o relay:

```bash
python3 tools/soullink/bridge.py \
  --backend procmem \
  --process melonDS \
  --relay <IP_DO_RELAY>:43383 \
  --room johto-duo \
  --inspect \
  --state-file /tmp/soullink_state.json
```

Se estiver usando **DeSmuME**, troque `--process melonDS` por `--process desmume` (ou passe o PID exato com `--pid <PID>` caso tenha mais de um emulador aberto na mesma máquina).

#### Permissão de leitura de memória no Linux (`ptrace_scope`)
Em muitas distros Linux, `cat /proc/sys/kernel/yama/ptrace_scope` vem como `1`, o que permite que apenas um processo-pai leia `/proc/<pid>/mem` do processo-filho. Se o bridge exibir erro de permissão ao anexar:
- **Opção 1 (temporária até o próximo reboot, mais simples em dev):**
  ```bash
  sudo sysctl -w kernel.yama.ptrace_scope=0
  ```
- **Opção 2 (sem `sudo`):** use o **Modo B** abaixo (`emu_bridge.lua` + `--backend mmap`).

---

### Modo B — Cross-platform com Lua + arquivo `mmap` (`--backend mmap`)

Funciona em **Windows, Linux e macOS** (BizHawk / DeSmuME) e não depende de `ptrace_scope`.

1. **No emulador (PC A e PC B):**
   - Abra a ROM `pokeheartgold.us.nds`.
   - Abra o console Lua do emulador (*Tools → Lua Console* no BizHawk, ou *Tools → Lua Scripting → New Lua Script Window* no DeSmuME) e carregue:
     ```text
     tools/soullink/emu_bridge.lua
     ```
   - Por padrão, o script cria/sincroniza o arquivo compartilhado em:
     - Linux/macOS: `/tmp/pokesoullink_mailbox.bin`
     - Windows: `pokesoullink_mailbox.bin` (no diretório atual)
   - *(Opcional)* Para usar outro caminho (por exemplo, 2 instâncias no mesmo PC), defina a variável de ambiente `SOULLINK_MAILBOX_FILE` antes de abrir o emulador.

2. **No terminal (em cada PC):**
   ```bash
   python3 tools/soullink/bridge.py \
     --backend mmap \
     --file /tmp/pokesoullink_mailbox.bin \
     --relay <IP_DO_RELAY>:43383 \
     --room johto-duo \
     --inspect \
     --state-file /tmp/soullink_state.json
   ```
   *(No Windows, passe `--file pokesoullink_mailbox.bin` ou o caminho definido em `SOULLINK_MAILBOX_FILE`.)*

---

## Passo 3 — Como Acompanhar a Conexão e os Pokémon

### 1. Acompanhamento ao vivo no terminal (`--inspect`)

Com `--inspect` ativo, o `bridge.py` imprime todos os pacotes trafegados em tempo real (`[TX]` = enviado pela sua ROM, `[RX]` = recebido do parceiro):

```text
[RX] RELAY_STATUS seq=1 relay=1 partnerOnline=0 peers=1
[TX] HANDSHAKE seq=2 room='johto-duo' trainer='ALEX' tid=0xD6EA7AE6 rev=0 nextEventSeq=1 partnerLastSeq=0
[RX] RELAY_STATUS seq=2 relay=1 partnerOnline=1 peers=2
[RX] HANDSHAKE seq=2 room='johto-duo' trainer='GOLD' tid=0xBEEF1337 rev=0 nextEventSeq=1 partnerLastSeq=0
[TX] PARTY_UPDATE seq=4 rev=0 count=6: species=#383 Lv.100 HP=354/354 loc=PARTY slot=0 met=232 pid=0xCB0DA008 | ...
[RX] FULL_SNAPSHOT seq=5 rev=0 range=0..11/34: ...
[RX] FULL_SNAPSHOT seq=6 rev=0 range=12..23/34: ...
[RX] FULL_SNAPSHOT seq=7 rev=0 range=24..33/34 LAST: ...
[RX] MON_EVENT seq=17 event=FAINTED evSeq=1 rev=1 species=#383 Lv.100 HP=0/354 loc=FAINTED_DEAD slot=0 met=232 pid=0xCB0DA008 [DEAD]
[TX] ACK seq=15 ackedEventSeq=1 partnerRev=0
[TX] HEARTBEAT seq=18 rev=0 localMons=34
```

O que observar para confirmar que tudo está saudável:
- **`RELAY_STATUS ... partnerOnline=1 peers=2`**: os dois PCs estão conectados na mesma sala.
- **`HANDSHAKE` (TX e RX)**: ambos trocaram nome do treinador, `tid` e `room`.
- **`FULL_SNAPSHOT ... LAST`**: o roster completo (Party + PC Boxes) foi sincronizado e publicado atomicamente na RAM do parceiro.
- **`MON_EVENT` + `ACK`**: eventos semânticos (`CAUGHT`, `FAINTED`, `BOXED`, `WITHDRAWN`, `RELEASED`, `EVOLVED`) estão chegando e sendo confirmados.
- **`HEARTBEAT` a cada ~3s**: confirma que o loop da ROM (`NitroMain`), a Mailbox e o socket TCP continuam vivos.

---

### 2. Painel ao vivo via `--state-file` (espelho JSON)

Ao passar `--state-file /tmp/soullink_state.json`, o bridge mantém um espelho JSON atualizado atomicamente a cada mudança de estado:

```json
{
  "room": "johto-duo",
  "relay_connected": true,
  "partner_online": true,
  "peer_count": 2,
  "local": {
    "trainer_id": 3605691110,
    "trainer_name": "ALEX",
    "revision": 0,
    "party": [ ... ],
    "roster": { "0xCB0DA008:0xD6EABEE6": { ... } }
  },
  "partner": {
    "trainer_id": 3203339063,
    "trainer_name": "GOLD",
    "revision": 2,
    "party": [
      {
        "personality": 3406667784,
        "species": 383,
        "level": 100,
        "hp": 0,
        "max_hp": 354,
        "met_location": 232,
        "location_name": "FAINTED_DEAD",
        "is_dead": true,
        "is_shiny": false
      }
    ],
    "roster": { ... }
  }
}
```

Você pode abrir um segundo terminal para acompanhar a party do parceiro atualizando a cada segundo:

```bash
python3 - <<'PY'
import json, time

STATE_FILE = "/tmp/soullink_state.json"

try:
    while True:
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            # O bridge so cria o arquivo na primeira mudanca de estado (ex.: relay indisponivel no inicio).
            print("\033[H\033[J", end="")
            print(f"Aguardando a primeira atualizacao do bridge em {STATE_FILE}...")
            time.sleep(1)
            continue
        p = d["partner"]
        print("\033[H\033[J", end="")
        print(f"Sala: {d['room']} | Relay: {d['relay_connected']} | Parceiro online: {d['partner_online']} ({p['trainer_name']})")
        print(f"Roster do parceiro: {len(p['roster'])} Pokemon")
        for i, m in enumerate(p["party"], 1):
            dead = " [DEAD]" if m.get("is_dead") else ""
            print(f"  #{i} species={m['species']:>3} Lv.{m['level']:<3} HP {m['hp']:>3}/{m['max_hp']:<3} loc={m['location_name']} area={m['met_location']}{dead}")
        time.sleep(1)
except KeyboardInterrupt:
    pass
PY
```

*(O arquivo só aparece depois da primeira mudança de estado que o bridge registra. Se o relay estiver fora do ar quando o bridge sobe, o painel mostra uma mensagem de espera e tenta de novo a cada segundo até o arquivo existir.)*

*(Nota: se o caminho do `--state-file` ficar temporariamente indisponível, o bridge apenas registra um aviso e continua encaminhando os pacotes normalmente.)*

---

### 3. Verificando a Persistência Local no Save (`.sav` / `.dsv`)

Sempre que você **salvar o jogo normalmente pelo menu SAVE**, a ROM grava automaticamente o estado do SoulLink (seu tracking + último estado conhecido do parceiro + outbox pendente) no **`ExtraSaveChunk #6`** (páginas `47..49` nos dois bancos espelhados da Flash de 512 KB, sem quebrar saves existentes).

Se essa gravação do SoulLink falhar na Flash, o save principal continua valendo e o jogo segue, mas a ROM liga o bit `SL_ROM_FLAG_SAVE_FLUSH_FAILED` (`0x04`) em `romFlags` da mailbox e o `bridge.py` registra um aviso: `ROM could not write the SoulLink checkpoint (ExtraSaveChunk #6) to Flash`. Até lá, o progresso do SoulLink desde o último checkpoint bom fica só na RAM. Salve de novo no jogo para tentar outra vez. Quando o bit desliga, o bridge registra `ROM no longer reports a SoulLink checkpoint (ExtraSaveChunk #6) write failure`; o bit também desliga quando você carrega um save ou começa um New Game, então essa linha sozinha não prova que a nova tentativa deu certo. Se o jogo for reiniciado antes de uma gravação bem-sucedida, o bridge registra um aviso de que o progresso que não chegou à Flash pode ter sido perdido.

Para confirmar no disco que o seu `.sav` ou `.dsv` gravou os dados do parceiro:

```bash
python3 - /caminho/para/pokeheartgold.us.dsv <<'PY'
import struct, sys

def crc16_ccitt(buf):
    crc = 0xFFFF
    for b in buf:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
    return crc

def is_newer_saveno(a, b):
    if a == 0xFFFFFFFF and b == 0:
        return False
    if a == 0 and b == 0xFFFFFFFF:
        return True
    return a > b

CHUNK_MAGIC = struct.pack("<I", 0x20060623)
BANK_SIZE = 0x40000
PROFILE_ID_OFFSET = 0x74  # SysInfo + CRC (0x60) + Options (4) + nome do treinador (16 bytes)

def main_save_trainer_id(data):
    """Trainer ID do bloco geral mais recente do save principal, o mesmo que a ROM compara."""
    best = None
    for base in (0, BANK_SIZE):
        pos = data.find(CHUNK_MAGIC, base + 8, base + BANK_SIZE)
        while pos != -1:
            start = pos - 8  # rodape: count, size, magic, slot, crc
            count, size = struct.unpack_from("<II", data, start)
            slot, crc = struct.unpack_from("<HH", data, start + 12)
            if slot == 0 and size == start + 16 - base and crc == crc16_ccitt(data[base:start]):
                tid = struct.unpack_from("<I", data, base + PROFILE_ID_OFFSET)[0]
                if best is None or is_newer_saveno(count, best[0]):
                    best = (count, tid)
                break
            pos = data.find(CHUNK_MAGIC, pos + 4, base + BANK_SIZE)
    return None if best is None else best[1]

with open(sys.argv[1], "rb") as f:
    data = f.read()

SIZES = (0x2D18, 0x26D0)  # v2 atual, v1 legado
best = None
for bank, off in ((0, 47 * 0x1000), (1, 0x40000 + 47 * 0x1000)):
    matched = None
    for sz in SIZES:
        if len(data) < off + sz + 16:
            continue
        fmagic, saveno, size, idx, crc = struct.unpack_from("<IIIHH", data, off + sz)
        calc = crc16_ccitt(data[off : off + sz + 14])
        if fmagic == 0x20060623 and idx == 6 and size == sz and crc == calc:
            matched = (saveno, sz, fmagic, idx, crc, calc)
            break
    if matched is None:
        print(f"Espelho {bank} (0x{off:05X}): FOOTER INVALIDO")
        continue
    saveno, sz, fmagic, idx, crc, calc = matched
    magic, ver, flags = struct.unpack_from("<IHH", data, off)
    print(f"Espelho {bank} (0x{off:05X}): FOOTER OK saveno={saveno} magic=0x{magic:08X} ver={ver} size=0x{sz:X} crc=0x{crc:04X}/0x{calc:04X}")
    if best is None or is_newer_saveno(saveno, best[0]):
        best = (saveno, bank, off, magic, ver, sz)

if not best:
    sys.exit("Nenhum espelho ExtraSaveChunk #6 valido encontrado.")

saveno, bank, off, magic, ver, sz = best
if magic != 0x534C5356 or ver not in (1, 2) or (ver == 2 and sz != 0x2D18) or (ver == 1 and sz != 0x26D0):
    sys.exit(f"Espelho ativo #{bank} (saveno={saveno}) tem payload SoulLink invalido (magic=0x{magic:08X}, ver={ver}, size=0x{sz:X}); a ROM rejeitara este chunk.")

room = data[off + 8 : off + 24].split(b"\x00", 1)[0].decode("ascii", "replace")
ltid, ptid = struct.unpack_from("<II", data, off + 0x18)
lmons, pmons = struct.unpack_from("<HH", data, off + 0x3C)
main_tid = main_save_trainer_id(data)
if main_tid is None:
    label = "Espelho selecionado (inspecao bruta; Trainer ID do save principal nao encontrado)"
elif ltid != 0 and main_tid != 0 and ltid != main_tid:
    label = "Espelho selecionado (inspecao bruta; a ROM NAO carrega este chunk)"
else:
    label = "Espelho ativo"
print(f"{label}: #{bank} (saveno={saveno}, v{ver}) | Sala: {room!r}")
print(f"Local TID: 0x{ltid:08X} ({lmons} mons) | Partner TID: 0x{ptid:08X} ({pmons} mons)")
if main_tid is None:
    print("Nao foi possivel ler o Trainer ID do save principal; nao da para confirmar se a ROM aceita este chunk.")
elif label == "Espelho ativo":
    print(f"Trainer ID do save principal: 0x{main_tid:08X} (a ROM aceita este espelho).")
else:
    sys.exit(f"Trainer ID do save principal (0x{main_tid:08X}) difere do Local TID do espelho (0x{ltid:08X}); a ROM rejeita este chunk e comeca um estado SoulLink vazio.")
PY
```

A ROM só carrega o chunk quando o `Local TID` gravado nele é zero ou igual ao Trainer ID do save principal. O script lê esse Trainer ID do bloco geral mais recente do save e só mostra **Espelho ativo** quando os dois conferem; se forem diferentes, a saída vira inspeção bruta do chunk e o script termina com erro, porque a ROM vai ignorar esses dados.

---

## Comportamento em Cenários Reais

- **Parceiro desconectou / caiu a internet:** você pode continuar jogando normalmente. Novos eventos (`CAUGHT`, `FAINTED`, `BOXED`, `RELEASED`, etc.) ficam guardados na `outbox` local (até 32 eventos) e são persistidos quando você salva. Assim que o parceiro reconectar, ocorre `FULL_SNAPSHOT` + replay ordenado da `outbox` até receber `ACK`.
- **Soft-reset da ROM ou reinício do emulador:** a ROM gera um novo `sessionGen` (`0x0054`) no boot; o `bridge.py` (e o `emu_bridge.lua`) detectam a nova geração, limpam índices antigos e disparam um novo `HANDSHAKE` + `FULL_SNAPSHOT` automaticamente.
- **Troca de sala (`--room` diferente):** a ROM limpa o estado/watermarks da sala antiga antes de entrar na nova sala, evitando misturar progresso entre duplas diferentes.
- **Morte em batalha mesmo com Revive:** o hook em `BtlCmd_TryFaintMon` registra `FAINTED` no instante em que o Pokémon do jogador chega a `0 HP` na batalha (exceto batalhas Link, Battle Frontier, Safari, Pal Park e Tutorial), enquanto o scan periódico a cada 20 frames cobre alterações fora de batalha (como veneno no overworld, cura, evolução e itens).

---

## Troubleshooting Rápido

| Sintoma | Causa provável | Solução |
|---|---|---|
| `bridge.py` fica preso em `Waiting for emulator...` no Linux | `ptrace_scope=1` bloqueando `/proc/<pid>/mem` ou nome do processo diferente | Cheque `ps aux \| grep -iE 'melonds\|desmume'`, passe `--pid <PID>`, ajuste `sudo sysctl -w kernel.yama.ptrace_scope=0` ou use `--backend mmap` + `emu_bridge.lua` |
| `Invalid --room: Room code length ... exceeds maximum of 15` | Código de sala com mais de 15 caracteres ASCII | Use no máximo 15 caracteres ASCII (ex.: `johto-duo`) |
| Um jogador entra e o outro cai imediatamente | Ambos carregaram uma cópia do mesmo save (mesmo `trainerId`) | Use saves com `Trainer ID` diferentes em cada instância |
| `Relay refused the connection: this room code is not allowed there` | O relay define `rooms` e o `--room` não está na lista | Use exatamente o código de sala configurado no relay |
| Bridge conecta e cai repetidamente, ou mostra erro de certificado/SSL | Só um dos lados usa TLS, ou o certificado não é confiável | Use `tls://` apenas quando o relay tiver `tls_cert` definido, com o domínio para o qual o certificado foi emitido |
| `partnerOnline=0` mesmo com os dois abertos | `--room` diferente entre PC A e PC B, ou porta TCP `43383` bloqueada no firewall | Confirme `--room` idêntico nos dois PCs e teste conectividade com `nc -zv <IP_DO_RELAY> 43383` |
| Emulador aberto, mas `SLMBOX01` não é encontrado | ROM aberta não é a ROM compilada deste repo (é uma ROM vanilla) | Abra `build/heartgold.us/pokeheartgold.us.nds` compilada a partir desta branch |

---

## Validação do Ambiente (Testes Automatizados)

Antes de jogar, você pode validar o protocolo, o relay, o bridge e o adaptador Lua em menos de 3 segundos:

```bash
python3 -m unittest discover -s tools/soullink -v
```

Saída esperada: todos os testes executados passam (`OK`).
