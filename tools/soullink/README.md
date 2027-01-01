# PokeSoulLink — Mini Relay TCP & Emulator RAM Mailbox Bridge

Ferramentas de PC (100% biblioteca padrão do Python 3, **zero dependências pip**) para conectar duas instâncias da ROM modificada de Pokémon HeartGold/SoulSilver em modo **SoulLink** em tempo real.

```text
[ROM DS - Jogador A] <== RAM Mailbox (0x2060B) ==> [bridge.py A]
                                                        |
                                                       TCP
                                                        v
                                                [relay_server.py]
                                                        ^
                                                       TCP
                                                        |
[ROM DS - Jogador B] <== RAM Mailbox (0x2060B) ==> [bridge.py B]
```

## Arquivos

| Arquivo | Função |
| --- | --- |
| `protocol.py` | Codec binário do protocolo (little-endian) e layout exato da `SoulLinkMailbox` (8288 bytes), espelhando as structs C da ROM byte-a-byte. |
| `config.py` | Carregador e validador de configuração unificada em TOML (`soullink.toml`), usando apenas `tomllib` da stdlib. |
| `soullink.example.toml` | Modelo documentado de configuração TOML para o `relay_server.py` e o `bridge.py`. |
| `soullink-relay.service` | Unit do systemd para hospedar o relay em um servidor Linux. |
| `relay_server.py` | Mini Relay TCP leve (`asyncio`) baseado em salas (estilo Anchor), com suporte a reconexão automática pelo mesmo `trainerId` e limite de peers por sala. |
| `bridge.py` | Bridge de PC que conecta a RAM Mailbox do emulador ao Mini Relay TCP, com reconexão exponencial, live inspector (`--inspect`) e espelho JSON opcional (`--state-file`). |
| `emu_bridge.lua` | Script Lua leve para **BizHawk** e **DeSmuME** que espelha a `SoulLinkMailbox` da Main RAM ARM9 para um arquivo compartilhado usado por `bridge.py --backend mmap`. |
| `test_e2e.py` | Suíte automatizada de testes unitários e ponta-a-ponta (simulando 2 ROMs, 2 bridges e o servidor TCP real). |

---

## Requisitos

- **Python 3.11+** (nenhum pacote externo necessário; `tomllib` da stdlib é usado para ler `.toml`).
- Emulador Nintendo DS:
  - **Linux (melonDS / DeSmuME)**: acesso direto via `/proc/<pid>/mem` (`--backend procmem`).
  - **Windows / macOS / Linux (BizHawk / DeSmuME)**: via script Lua `emu_bridge.lua` + `--backend mmap`.

---

## Como Usar

### 0. Configuração via TOML (Opcional)

Em vez de passar todas as flags pela linha de comando toda vez, você pode copiar o modelo `tools/soullink/soullink.example.toml` para `soullink.toml` (na raiz ou em `tools/soullink/soullink.toml` — já ignorado pelo `.gitignore`) e ajustar as seções `[relay]`, `[bridge]`, `[rules]` e `[randomizer]`:

```bash
cp tools/soullink/soullink.example.toml tools/soullink/soullink.toml
python3 tools/soullink/relay_server.py
python3 tools/soullink/bridge.py
```

- **Precedência:** flags da CLI > arquivo TOML > valores padrão.
- **Descoberta automática:** sem `--config`, os scripts verificam `SOULLINK_CONFIG`, depois `./soullink.toml` e por fim `tools/soullink/soullink.toml`.
- **Flags dedicadas:** use `--config caminho.toml` para apontar outro arquivo ou `--no-config` para ignorar qualquer `soullink.toml` local.

#### Seção `[randomizer]` (ROMs compiladas com `RANDOMIZER=1`)

```toml
[randomizer]
seed = 0                  # Inteiro 32-bit, hex ("0x..."), texto (hash FNV-1a) ou 0 / "" (auto Trainer ID)
sync_seed = true          # Sincroniza a seed do líder para o parceiro (false = seeds independentes)
similar_strength = true   # Balanceamento por BST similar (Similar Strength)
min_catch_rate = true     # Piso mínimo de catch rate (45) em batalha
ban_legendaries = false   # Bane lendários/míticos em encontros normais (lendário->lendário em estáticos/roamers)
ban_early_hazards = false # Bane Shedinja, Ditto, Unown, Smeargle e Wobbuffet
```

Todas as chaves acima também possuem flags correspondentes no `bridge.py`: `--randomizer-seed`, `--[no-]randomizer-sync-seed`, `--[no-]randomizer-similar-strength`, `--[no-]randomizer-min-catch-rate`, `--[no-]randomizer-ban-legendaries` e `--[no-]randomizer-ban-early-hazards`. A seed e as flags efetivas são persistidas no save do SoulLink.

### 1. Subir o Mini Relay TCP

Em uma máquina acessível aos dois jogadores (localhost, LAN, VPS ou túnel como Tailscale/ZeroTier/ngrok):

```bash
python3 tools/soullink/relay_server.py --host 0.0.0.0 --port 43383
```

Opções principais:
- `--host`: endereço de bind (padrão: `0.0.0.0`)
- `--port`: porta TCP (padrão: `43383`)
- `--max-room-size`: máximo de jogadores por sala (padrão: `2`)
- `-v / --verbose`: logs detalhados de conexão

Opções apenas no TOML, em `[relay]`:
- `rooms`: salas permitidas; o código da sala funciona como senha. **Defina sempre que o relay estiver acessível pela internet** (padrão: aceita qualquer sala).
- `tls_cert` / `tls_key`: TLS **opcional**; sem eles o relay usa TCP puro. Com eles, os bridges conectam com `--relay tls://dominio:43383`.

Para hospedar em uma VPS, veja [o tutorial](../../docs/soulink/tutorial-conexao-e-monitoramento.md#hospedar-o-relay-em-um-servidor-linux-público).

---

### 2. Conectar o Emulador via Bridge

#### Opção A: Linux direto na memória do emulador (`--backend procmem`)

Abra a ROM no **melonDS** (ou **DeSmuME**) e rode:

```bash
python3 tools/soullink/bridge.py \
  --relay 127.0.0.1:43383 \
  --room johto-duo \
  --backend procmem \
  --process melonDS \
  --inspect
```

O bridge localiza automaticamente o processo, escaneia as regiões graváveis em `/proc/<pid>/maps` + `/proc/<pid>/mem` pela assinatura `SLMBOX01` (`version=1`, `ringSize=4096`) e começa a sincronizar assim que a ROM inicializar a mailbox.

> **Nota de permissão no Linux (Yama ptrace):** Se aparecer erro de permissão ao abrir `/proc/<pid>/mem`, verifique `/proc/sys/kernel/yama/ptrace_scope` ou use a **Opção B (Lua + mmap)**, que não depende de `ptrace`.

#### Opção B: BizHawk / DeSmuME com Script Lua (`--backend mmap`)

1. No emulador (BizHawk ou DeSmuME), carregue a ROM e abra `tools/soullink/emu_bridge.lua` no Lua Console.
   - Opcionalmente defina a variável de ambiente `SOULLINK_MAILBOX_FILE` antes de abrir o emulador (padrão: `/tmp/pokesoullink_mailbox.bin` no Linux/macOS ou `pokesoullink_mailbox.bin` no Windows).
2. No terminal, inicie o bridge apontando para o mesmo arquivo:

```bash
python3 tools/soullink/bridge.py \
  --relay SEU_IP:43383 \
  --room johto-duo \
  --backend mmap \
  --file /tmp/pokesoullink_mailbox.bin \
  --inspect
```

---

### 3. Live Inspector e Espelho JSON

- `--inspect`: imprime no terminal todos os pacotes decodificados em tempo real (`HANDSHAKE`, `PARTY_UPDATE`, `MON_EVENT`, `FULL_SNAPSHOT`, `ACK`, `RELAY_STATUS`), incluindo espécie, nível, HP/maxHP, status, localização, `metLocation` e flag `DEAD`.
- `--state-file caminho/estado.json`: grava continuamente um espelho JSON atômico do estado local e do parceiro (útil para overlays de stream/OBS), mantendo o `.sav` da ROM como fonte primária de persistência.

Exemplo completo:

```bash
python3 tools/soullink/bridge.py \
  --relay 127.0.0.1:43383 \
  --room johto-duo \
  --backend procmem \
  --inspect \
  --state-file /tmp/soullink_overlay.json
```

---

## Resumo do Contrato Binário

Todos os campos são **little-endian (`<`)**:

- **Header do Pacote (`8 bytes`, `<HBBHH`)**: `magic=0x534C` (`4C 53`), `type (u8)`, `flags (u8)`, `seq (u16)`, `payloadLen (u16, 0..512)`.
- **Tipos de Pacote**:
  1. `SL_PKT_HANDSHAKE` (`48 B`)
  2. `SL_PKT_FULL_SNAPSHOT` (`12 + count*32 B`, máx. `12` registros por chunk)
  3. `SL_PKT_PARTY_UPDATE` (`200 B`, header + 6× `SoulLinkMonRecord`)
  4. `SL_PKT_MON_EVENT` (`40 B`, header + 1× `SoulLinkMonRecord`)
  5. `SL_PKT_ACK` (`8 B`)
  6. `SL_PKT_HEARTBEAT` (`8 B`)
  7. `SL_PKT_RELAY_STATUS` (`4 B`)
- **Registro de Pokémon (`SoulLinkMonRecord`, `32 bytes`, `<IIHHHHHHIBBBBI`)**: PID, OT ID, species, heldItem, metLocation, hp, maxHp, flags (`FORM`, `GENDER`, `IS_EGG`, `IS_SHINY`, `IS_DEAD`), status, level, location, boxIdx, slotIdx, lastUpdateTick.
- **RAM Mailbox (`SoulLinkMailbox`, `0x2060` = `8288 bytes`)**:
  - `0x0000..0x005F`: cabeçalho (`SLMBOX01`, `version=1`, `ringSize=4096`, heartbeats, flags, `roomCode[16]` com até 15 caracteres ASCII + NUL, ponteiros single-writer `txWriteIdx`/`txReadIdx`/`rxWriteIdx`/`rxReadIdx`, revisões, `partnerStatePtr`, `sessionGen` em `0x0054` e `bridgeAckGen` em `0x0058` para coordenação explícita de reset/sessão e metadados).
  - `0x0060..0x105F`: `txBuf[4096]` (ROM -> Bridge).
  - `0x1060..0x205F`: `rxBuf[4096]` (Bridge -> ROM).

---

## Executando os Testes

A partir da raiz do repositório:

```bash
python3 -m unittest discover -s tools/soullink -v
```

A suíte valida:
1. Tamanhos exatos, offsets e roundtrip binário de todas as structs e da RAM Mailbox.
2. Conexão de duas instâncias na mesma sala (`RELAY_STATUS`, `HANDSHAKE`, `FULL_SNAPSHOT`).
3. Captura em tempo real (`MON_EVENT(CAUGHT)` + `ACK` limpando a outbox).
4. Dano e desmaio/morte (`hp=0`, `SL_MON_FLAG_IS_DEAD`) refletidos imediatamente na party e no roster do parceiro.
5. Desconexão do parceiro, fila offline (outbox) e replay automático na reconexão até convergência completa.
6. Persistência em `.sav` preservando o conhecimento do parceiro mesmo antes de reconectar.
7. Isolamento entre salas distintas, wrap-around dos ring buffers de 4096 bytes e substituição limpa de reconexões com o mesmo `trainerId`.
