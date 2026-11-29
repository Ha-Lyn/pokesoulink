# Arquitetura Técnica do Multiplayer no Ship of Harkinian (Shipwright)

> **Base de código analisada:** [`HarbourMasters/Shipwright`](https://github.com/HarbourMasters/Shipwright) — commit [`ecf3aaf02a`](https://github.com/HarbourMasters/Shipwright/tree/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49) (branch `develop`).
> Todos os links de arquivo e linha neste documento apontam diretamente para essa revisão no GitHub.

---

## Sumário

1. [Visão Geral](#1-visão-geral)
2. [Stack Tecnológica e Camada de Rede (`Network`)](#2-stack-tecnológica-e-camada-de-rede-network)
3. [Modelo de Concorrência e Filas Thread-Safe (`Anchor`)](#3-modelo-de-concorrência-e-filas-thread-safe-anchor)
4. [Estruturas de Estado: Clientes e Sala](#4-estruturas-de-estado-clientes-e-sala)
5. [Renderização e Simulação de Outros Jogadores (`DummyPlayer`)](#5-renderização-e-simulação-de-outros-jogadores-dummyplayer)
6. [Sistema de Hooks (`GameInteractor`) e Sincronização de Mundo](#6-sistema-de-hooks-gameinteractor-e-sincronização-de-mundo)
7. [Sincronização de Save, Itens, Flags e Randomizer](#7-sincronização-de-save-itens-flags-e-randomizer)
8. [PvP (`DAMAGE_PLAYER`) e Teleporte (`REQUEST_TELEPORT` / `TELEPORT_TO`)](#8-pvp-damage_player-e-teleporte-request_teleport--teleport_to)
9. [Catálogo Completo de Pacotes do Protocolo Anchor](#9-catálogo-completo-de-pacotes-do-protocolo-anchor)
10. [Multiplayer Local: Ivan Co-op (`En_Partner`)](#10-multiplayer-local-ivan-co-op-en_partner)

---

## 1. Visão Geral

*The Legend of Zelda: Ocarina of Time* foi projetado originalmente para o Nintendo 64 como um jogo estritamente single-player, fortemente acoplado a estruturas globais como `gSaveContext` e a uma única instância de `Player` (`ACTOR_PLAYER`).

No **Ship of Harkinian (Shipwright)**, o multiplayer foi implementado em duas modalidades distintas:

1. **Anchor (Multiplayer Online — 2 ou mais jogadores):** Sistema cliente-servidor baseado em salas (*rooms*) e times (*teams*). Permite ver e ouvir outros jogadores em tempo real na mesma cena, compartilhar itens/flags/checks de Randomizer em modo cooperativo, ativar PvP, visualizar jogadores no minimapa e teleportar-se até eles.
2. **Ivan Co-op (Multiplayer Local — 2 jogadores no mesmo PC):** Um modo extra onde o segundo jogador controla uma fada parceira (`ACTOR_EN_PARTNER`, chamada Ivan) capaz de interagir com o cenário e quebrar objetos à distância.

---

## 2. Stack Tecnológica e Camada de Rede (`Network`)

A camada de transporte genérica fica em [`soh/soh/Network/Network.h`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Network.h) e [`soh/soh/Network/Network.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Network.cpp).

### Tecnologias utilizadas
* **C++ / C (interoperabilidade via `extern "C"`):** Toda a camada de rede e hooks é escrita em C++ moderno, interagindo diretamente com as structs e funções em C da decompilação do OoT (`PlayState`, `Player`, `Actor`, `SaveContext`).
* **`SDL2_net` (`<SDL2/SDL_net.h>`):** Biblioteca multiplataforma de sockets TCP usada para resolução de DNS (`SDLNet_ResolveHost`), abertura de conexão (`SDLNet_TCP_Open`), multiplexing/polling não-bloqueante (`SDLNet_SocketSet` + `SDLNet_CheckSockets`), leitura (`SDLNet_TCP_Recv`) e escrita (`SDLNet_TCP_Send`).
* **`nlohmann/json` (`<nlohmann/json.hpp>`):** Biblioteca de serialização/desserialização JSON em C++, usada tanto para os pacotes de controle quanto para serializar structs complexas do jogo (como `SaveContext`, `Inventory`, `PosRot`, `Vec3f`) em [`JsonConversions.hpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/JsonConversions.hpp).
* **`spdlog`:** Logging estruturado para depuração de pacotes e erros de socket.
* **ImGui (`libultraship` / `SohGui`):** Interface de configuração de sala, host, porta, cor, nome e janela de status da sala ([`Menu.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Menu.cpp)).

### Framing do protocolo sobre TCP
Como o TCP é um fluxo contínuo de bytes (*byte stream*) e não preserva fronteiras de mensagens, a classe `Network` adota **delimitação por caractere nulo (`\0`)**:

* **Envio:** [`Network::SendDataToRemote`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Network.cpp#L49-L56) envia `strlen(payload) + 1` bytes, incluindo explicitamente o terminador `\0` da string gerada por `payload.dump().c_str()`.
* **Recebimento e remontagem:** Em [`Network::ReceiveFromServer`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Network.cpp#L99-L121), os chunks lidos em blocos de 512 bytes (`char remoteDataReceived[512]`) são acumulados no buffer `std::string receivedData`. Um loop busca `receivedData.find('\0')`, extrai cada pacote completo, remove do buffer e o entrega a [`Network::HandleRemoteJson`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Network.cpp#L143-L158), que faz o `nlohmann::json::parse` e invoca o método virtual `OnIncomingJson`.

### Loop de conexão e reconexão automática
Quando [`Network::Enable`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Network.cpp#L6-L23) é chamado (no Anchor, conectando por padrão em `anchor.hm64.org:43383`, conforme [`Anchor::Enable`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Anchor.cpp#L16-L21)):

1. Resolve o endereço do servidor com `SDLNet_ResolveHost`.
2. Sobe `receiveThread = std::thread(&Network::ReceiveFromServer, this)`.
3. Enquanto `isEnabled` for `true`, tenta conectar em loop com `SDLNet_TCP_Open` ([`Network.cpp:62-74`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Network.cpp#L62-L74)). Ao conectar, chama `OnConnected()`.
4. Entra no loop de leitura/escrita usando `SDLNet_CheckSockets(socketSet, 0)` (timeout `0`, não-bloqueante), processando pacotes de saída via `ProcessOutgoingPackets()` a cada iteração ([`Network.cpp:82-97`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Network.cpp#L82-L97)).
5. Se `SDLNet_TCP_Recv` retornar `0` ou `-1`, fecha o socket, chama `OnDisconnected()` e o loop externo tenta reconectar automaticamente.

---

## 3. Modelo de Concorrência e Filas Thread-Safe (`Anchor`)

O código do jogo (atores, `PlayState`, `SaveContext`, áudio, renderização) **não é thread-safe**. Manipular estruturas do OoT diretamente a partir da `receiveThread` causaria corrupção de memória e crashes.

Para isolar a thread de rede da thread principal do jogo, [`Anchor`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Anchor.h#L73-L84) (que herda de `Network`) implementa um padrão **Produtor-Consumidor duplo** com duas filas `std::queue<nlohmann::json>` protegidas por `std::mutex`:

```mermaid
sequenceDiagram
    participant Game as Thread do Jogo (Main Loop)
    participant OutQ as outgoingPacketQueue + mutex
    participant Net as Thread de Rede (receiveThread)
    participant Srv as Servidor Anchor (TCP)
    participant InQ as incomingPacketQueue + mutex

    Game->>OutQ: SendJsonToRemote() -> push(payload)
    Net->>OutQ: ProcessOutgoingPackets() -> swap()
    Net->>Srv: SDLNet_TCP_Send(json + '\0')

    Srv->>Net: SDLNet_TCP_Recv() -> parse JSON
    Net->>InQ: OnIncomingJson() -> push(payload)
    Game->>InQ: OnGameFrameUpdate -> ProcessIncomingPacketQueue() -> swap()
    Game->>Game: Dispatch para HandlePacket_*()
```

Detalhes importantes de implementação:

* **Swap sob lock curto:** Tanto [`Anchor::ProcessOutgoingPackets`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Anchor.cpp#L43-L61) quanto [`Anchor::ProcessIncomingPacketQueue`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Anchor.cpp#L111-L179) adquirem o `std::lock_guard<std::mutex>`, trocam a fila compartilhada com uma fila local via `.swap()` e liberam o mutex imediatamente antes de fazer I/O ou executar handlers.
* **Exceção do `HANDSHAKE`:** Em [`Anchor::SendJsonToRemote`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Anchor.cpp#L63-L81), se o tipo do pacote for `HANDSHAKE`, ele é enviado diretamente via `Network::SendJsonToRemote(payload)` (pois `OnConnected()` já está executando na thread de rede).
* **Filtro de compatibilidade de versão:** Em [`Anchor::OnIncomingJson`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Anchor.cpp#L96-L104), pacotes de clientes com `clientVersion` (hash de commit `gGitCommitHash`, [`Anchor.h:116`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Anchor.h#L116)) diferente são descartados, **exceto** `ALL_CLIENT_STATE`, `UPDATE_CLIENT_STATE` e `PLAYER_UPDATE` — permitindo que jogadores em versões ligeiramente diferentes ainda se vejam no mundo sem corromper flags/itens.
* **Prevenção de eco/loop infinito:** Durante o processamento de cada pacote recebido, [`Anchor::ProcessIncomingPacketQueue`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Anchor.cpp#L126-L177) liga a flag `isProcessingIncomingPacket = true` (e `false` ao final). Handlers de envio como `SendPacket_GiveItem` e `SendPacket_EntranceDiscovered` checam essa flag para não retransmitir de volta um evento que acabou de chegar da rede.

---

## 4. Estruturas de Estado: Clientes e Sala

### `AnchorClient` ([`Anchor.h:22-63`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Anchor.h#L22-L63))
Cada cliente conectado na sala é mantido em `std::map<uint32_t, AnchorClient> clients` ([`Anchor.h:143`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Anchor.h#L143)), dividido em duas categorias de campos:

1. **Estado persistente/metadados (cacheado no servidor via `UPDATE_CLIENT_STATE` / `ALL_CLIENT_STATE`):**
   * `clientId`, `name`, `color` (`Color_RGB8`), `clientVersion`, `teamId`, `online`, `self`, `seed` (Randomizer), `isSaveLoaded`, `isGameComplete`, `sceneNum`, `curRoomNum`, `entranceIndex`.
2. **Estado em tempo real (atualizado a cada frame via `PLAYER_UPDATE` apenas na mesma cena):**
   * `linkAge`, `posRot` (`PosRot`), `jointTable[24]` (`Vec3s`), `movementFlags`, `prevTransl`, `upperLimbRot`, `currentBoots`, `currentShield`, `currentTunic`, `stateFlags1`, `stateFlags2`, `buttonItem0`, `itemAction`, `heldItemAction`, `modelGroup`, `invincibilityTimer`, `unk_85C`, `unk_862`, `actionVar1`, além do estado de áudio da Ocarina (`ocarinaNote`, `ocarinaModulator`, `ocarinaBend`) e o ponteiro `Player* player` para o `DummyPlayer` local.

### `RoomState` ([`Anchor.h:65-71`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Anchor.h#L65-L71))
Controla as regras globais da sala (definidas pelo dono da sala, `ownerClientId`):

| Campo | Valores | Significado |
|---|---|---|
| `pvpMode` | `0`, `1`, `2` | `0` = desligado, `1` = ligado (sem fogo amigo), `2` = ligado com fogo amigo |
| `showLocationsMode` | `0`, `1`, `2` | `0` = nenhum, `1` = apenas time, `2` = todos |
| `teleportMode` | `0`, `1`, `2` | `0` = desligado, `1` = apenas time, `2` = todos |
| `syncItemsAndFlags` | `0`, `1` | `0` = desligado, `1` = sincronização co-op ligada |

Na sala pública **`soh-global`**, [`Anchor::PrepRoomState`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/UpdateRoomState.cpp#L16-L23) força todas essas opções para `0` (apenas presença visual, sem PvP, sem teleporte e sem sincronização de save).

---

## 5. Renderização e Simulação de Outros Jogadores (`DummyPlayer`)

Esta é uma das partes mais engenhosas do código. Como o jogo assume que existe apenas um ator na lista `ACTORCAT_PLAYER`, o Anchor cria os outros jogadores **spawnando um `ACTOR_PLAYER` e "sequestrando" sua inicialização** para transformá-lo em um NPC controlado pelos pacotes de rede.

### 5.1. Spawn e "Sequestro" do Ator
1. Em [`Anchor::RefreshClientActors`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Anchor.cpp#L199-L229):
   * Primeiro, percorre `gPlayState->actorCtx.actorLists[ACTORCAT_NPC]` e mata todos os `DummyPlayer` antigos (`actor->id == ACTOR_EN_OE2 && actor->update == DummyPlayer_Update`), removendo também suas *nametags*.
   * Para cada cliente online (exceto `client.self`), seta `spawningDummyPlayerForClientId = clientId` e chama `Actor_Spawn(..., ACTOR_PLAYER, ...)`.
2. Imediatamente, o hook `ShouldActorInit` para `ACTOR_PLAYER` em [`HookHandlers.cpp:70-85`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/HookHandlers.cpp#L70-L85) intercepta o spawn:
   * Se `spawningDummyPlayerForClientId != 0`:
     * Associa o `clientId` ao `Actor*` usando o sistema `ObjectExtension` ([`Anchor.cpp:185-197`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Anchor.cpp#L185-L197)), evitando sobrescrever campos da struct `Actor`.
     * Move o ator da lista `ACTORCAT_PLAYER` para `ACTORCAT_NPC` via `Actor_ChangeCategory`.
     * Troca `actor->id = ACTOR_EN_OE2` (um ID de ator não utilizado no jogo final).
     * Substitui os 4 ponteiros de função do ator:
       * `actor->init = DummyPlayer_Init`
       * `actor->update = DummyPlayer_Update`
       * `actor->draw = DummyPlayer_Draw`
       * `actor->destroy = DummyPlayer_Destroy`

### 5.2. Inicialização (`DummyPlayer_Init`)
Em [`DummyPlayer.cpp:49-94`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/DummyPlayer.cpp#L49-L94):
* Modelado a partir de `EnTorch2_Init` (Dark Link) e `Player_Init`.
* Define `actor->room = -1` para que o `DummyPlayer` não seja descarregado quando o jogador local troca de sala dentro da mesma cena.
* Faz um **swap temporário de `gSaveContext.linkAge`** com `client.linkAge` antes de chamar `play->playerInit(player, play, gPlayerSkelHeaders[client.linkAge])` e restaura em seguida ([`DummyPlayer.cpp:62-87`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/DummyPlayer.cpp#L62-L87)).
* Libera o slot de rastro de espada (`Effect_Delete(play, player->meleeWeaponEffectIndex)`) para não esgotar o pool de efeitos visuais do jogo quando há muitos jogadores na cena ([`DummyPlayer.cpp:74-75`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/DummyPlayer.cpp#L74-L75)).
* Configura o colisor cilíndrico (`BUMP_HOOKABLE` — inclusive permitindo usar o Hookshot em outros jogadores!) e atribui a `DummyPlayerDamageTable`.
* Registra a *nametag* acima da cabeça do jogador (exceto na sala global).

### 5.3. Atualização Frame a Frame (`DummyPlayer_Update` + `PLAYER_UPDATE`)
* **Envio (`SendPacket_PlayerUpdate`):** Chamado a cada frame pelo hook `OnPlayerUpdate` ([`HookHandlers.cpp:87-99`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/HookHandlers.cpp#L87-L99)). Em [`PlayerUpdate.cpp:21-77`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/PlayerUpdate.cpp#L21-L77):
  * Primeiro verifica se há pelo menos 1 outro jogador online na mesma `sceneNum`. Se não houver, retorna imediatamente (economia de banda).
  * Empacota posição, rotação, idade, **72 inteiros** representando as 24 juntas `(x, y, z)` do `player->skelAnime.jointTable`, `prevTransl`, `movementFlags`, `upperLimbRot`, equipamentos, `stateFlags1`/`2` (limpando `PLAYER_STATE2_DISABLE_DRAW`), `buttonItem0`, `itemAction`, `heldItemAction`, `modelGroup`, `invincibilityTimer` e variáveis de ação.
  * Envia uma cópia direcionada (`targetClientId`) para cada cliente na mesma cena.
* **Recebimento (`HandlePacket_PlayerUpdate`):** Em [`PlayerUpdate.cpp:79-117`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/PlayerUpdate.cpp#L79-L117), copia os dados recebidos para `clients[clientId]`. Se o `linkAge` mudou (ex.: o jogador puxou ou devolveu a Master Sword), marca `shouldRefreshActors = true` para recriar o esqueleto correto.
* **Aplicação (`DummyPlayer_Update`):** Em [`DummyPlayer.cpp:103-221`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/DummyPlayer.cpp#L103-L221):
  * Se o cliente remoto não estiver na mesma cena (ou estiver offline/sem save), move o ator para `(-9999, -9999, -9999)` e zera `shadowAlpha`.
  * Caso contrário, copia posição, rotação, `jointTable`, equipamentos e estados para a struct `Player`, e executa `SkelAnime_UpdateTranslation` escalado por idade ([`DummyPlayer.cpp:144-164`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/DummyPlayer.cpp#L144-L164)) para que deslocamentos raiz da animação (como rolar ou pular) fiquem fiéis.
  * Se `modelGroup` mudou, faz novamente o hack de swap temporário de `gSaveContext.linkAge` e `buttonItems[0]` para chamar `Player_SetModelGroup` ([`DummyPlayer.cpp:166-175`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/DummyPlayer.cpp#L166-L175)).

### 5.4. Renderização e Destruição (`DummyPlayer_Draw` e `DummyPlayer_Destroy`)
* **`DummyPlayer_Draw`** ([`DummyPlayer.cpp:223-248`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/DummyPlayer.cpp#L223-L248)): Troca temporariamente `gSaveContext.linkAge` e `gSaveContext.equips.buttonItems[0]` pelos do cliente remoto, invoca a função nativa `Player_Draw((Actor*)player, play)` e restaura os originais. A cor da túnica é aplicada pelo hook `VB_APPLY_TUNIC_COLOR` em [`HookHandlers.cpp:178-201`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/HookHandlers.cpp#L178-L201).
* **`DummyPlayer_Destroy`** ([`DummyPlayer.cpp:250-263`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/DummyPlayer.cpp#L250-L263)): Restaura `actor->id = ACTOR_PLAYER` antes da destruição para que o contador `numLoaded` da `ActorDB` seja decrementado corretamente (evitando *asserts* em debug) e limpa `client.player = nullptr` para evitar *use-after-free*.

---

## 6. Sistema de Hooks (`GameInteractor`) e Sincronização de Mundo

O Anchor praticamente **não altera o código-fonte original dos atores do jogo** diretamente. Em vez disso, registra hooks condicionais (`COND_HOOK`, `COND_ID_HOOK`, `COND_VB_SHOULD`) vinculados à condição `isConnected` em [`Anchor::RegisterHooks`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/HookHandlers.cpp#L56-L562). Quando desconectado, os hooks são automaticamente desativados.

### Categorias de hooks registrados
1. **Ciclo de vida e presença:**
   * `OnSceneSpawnActors` / `OnPresentFileSelect` → envia `UPDATE_CLIENT_STATE` e chama `RefreshClientActors()`.
   * `OnPlayerUpdate` → solicita estado do time após carregar save, atualiza atores pendentes e envia `PLAYER_UPDATE`.
   * `OnGameFrameUpdate` → chama `ProcessIncomingPacketQueue()`.
   * `OnLoadGame` / `OnSaveFile` → sincroniza o estado completo do time ao carregar ou salvar.
2. **Áudio posicional:**
   * `OnPlayerSfx` → envia `PLAYER_SFX` para clientes na mesma cena; o receptor chama `Player_PlaySfx((Actor*)client.player, sfxId)` ([`PlayerSfx.cpp:15-43`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/PlayerSfx.cpp#L15-L43)).
   * `OnOcarinaNote` → envia `OCARINA_SFX` com nota, modulador e *pitch bend*; o receptor toca `NA_SE_OC_OCARINA` na posição projetada do `DummyPlayer` ([`OcarinaSfx.cpp:17-62`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/OcarinaSfx.cpp#L17-L62)).
3. **Sincronização reativa de atores na cena** ([`HookHandlers.cpp:205-416`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/HookHandlers.cpp#L205-L416)):
   * Como muitos atores do OoT só leem flags de cena no momento do spawn (e não todo frame), o Anchor injeta hooks `ShouldActorUpdate` / `OnActorUpdate` / `VB_*` para que, se um colega de time ativar uma flag remotamente enquanto você está na mesma cena, o ator reaja imediatamente:
     * **Colecionáveis e Corações de Boss:** `ACTOR_EN_ITEM00`, `ACTOR_ITEM_B_HEART` → `Actor_Kill`.
     * **Gold Skulltulas e Tokens:** `ACTOR_EN_SI`, `ACTOR_EN_SW` → checam `GET_GS_FLAGS` e somem.
     * **Paredes explosíveis, pedras e pilares:** `ACTOR_BG_BOMBWALL`, `ACTOR_BG_BREAKWALL`, `ACTOR_BG_HAKA_ZOU`, `ACTOR_BG_HIDAN_HAMSTEP`, `ACTOR_BG_HIDAN_HROCK`, `ACTOR_BG_JYA_BOMBCHUIWA`, `ACTOR_BG_JYA_BOMBIWA`, `ACTOR_BG_MIZU_BWALL`, `ACTOR_BG_SPOT08/11/17_BAKUDANKABE`, `ACTOR_OBJ_BOMBIWA`, `ACTOR_OBJ_HAMISHI`, `VB_HAMMER_TOTEM_BREAK`, `VB_FIRE_TEMPLE_BOMBABLE_WALL_BREAK` → injetam `AC_HIT` no colisor ou quebram diretamente com som.
     * **Gelo e teias:** `ACTOR_BG_ICE_SHELTER` (derrete com `BgIceShelter_SetupMelt`), `ACTOR_BG_YDAN_SP` (queima com `BgYdanSp_BurnWeb`).
     * **Portas trancadas:** `ACTOR_DOOR_SHUTTER`, `ACTOR_EN_DOOR` → decrementam `unlockTimer`/`lockTimer` para abrir.
4. **Minimapa (`OnMinimapDrawCompassIcons`):**
   * Em [`HookHandlers.cpp:427-559`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/HookHandlers.cpp#L427-L559), desenha setas (`gCompassArrowDL`) via display lists do N64 (`OVERLAY_DISP++`) com a cor e rotação de cada jogador na mesma cena (e na mesma sala, dentro de dungeons), respeitando `showLocationsMode` e *Mirrored World*.

---

## 7. Sincronização de Save, Itens, Flags e Randomizer

A sincronização cooperativa só ocorre entre jogadores com o mesmo `TeamId` e quando `roomState.syncItemsAndFlags == 1`.

### 7.1. Eventos Incrementais (Tempo Real + Fila Offline)
Pacotes de progresso marcam `payload["addToQueue"] = true`. O servidor retransmite imediatamente aos colegas online **e** armazena o pacote em uma fila do time para quem conectar depois:

* **Itens (`GIVE_ITEM` — [`GiveItem.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/GiveItem.cpp)):**
  * Disparado por `OnItemReceive` ([`HookHandlers.cpp:162-171`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/HookHandlers.cpp#L162-L171)).
  * Entrega itens vanilla via `Item_Give` e itens de Randomizer via `Randomizer_Item_Give`.
  * Trata casos especiais: cura completa ao receber Heart Container/Piece, consolidação de 4 Heart Pieces em 1 coração cheio ([`GiveItem.cpp:76-88`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/GiveItem.cpp#L76-L88)), `RG_ICE_TRAP` via `pendingIceTrapCount` com contador anti-eco `incomingIceTrapsFromAnchor`, e ignora envio da Master Sword na luta final contra Ganon.
* **Itens de Dungeon (`UPDATE_DUNGEON_ITEMS` — [`UpdateDungeonItems.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/UpdateDungeonItems.cpp)):**
  * Sincroniza `dungeonItems[mapIndex]` (mapa, bússola, Boss Key) e `dungeonKeys[mapIndex]` (chaves pequenas) quando coletadas ou gastas (`OnDungeonKeyUsed`).
* **Flags (`SET_FLAG` / `UNSET_FLAG` — [`SetFlag.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/SetFlag.cpp), [`UnsetFlag.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/UnsetFlag.cpp)):**
  * Usa `sceneNum == SCENE_ID_MAX` como sentinela para flags globais (`eventChkInf`, `itemGetInf`, `infTable`, `randomizerInf`, etc.) e `0 <= sceneNum < SCENE_ID_MAX` para flags de cena (`chest`, `swch`, `clear`, `collect`).
  * Aplica as mudanças via `GameInteractionEffect::SetFlag` / `SetSceneFlag` / `UnsetFlag` / `UnsetSceneFlag`.
  * **Proteções anti-softlock explícitas** ([`SetFlag.cpp:61-81`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/SetFlag.cpp#L61-L81)): ignora sincronização das flags de nível da água do **Water Temple** (`0x1C`, `0x1D`, `0x1E`), do elevador do **Forest Temple** (`0x1B`), do início do timer de colapso da **Ganon's Tower** (`0x36`) e da cutscene das **Great Fairies** (`0x38`).
  * Trata substituições de inventário dependentes de flag (ex.: converter Ruto's Letter em garrafa vazia quando King Zora se move; avançar itens da sequência de troca adulta quando uma flag de trade é removida).
* **Randomizer (`SET_CHECK_STATUS` e `ENTRANCE_DISCOVERED`):**
  * [`SetCheckStatus.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/SetCheckStatus.cpp) sincroniza o status e *skipped* de cada `RandomizerCheck` e recalcula o Check Tracker (`RecalculateAllAreaTotals`, `RecalculateAvailableChecks`).
  * [`EntranceDiscovered.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/EntranceDiscovered.cpp) propaga entradas descobertas no Entrance Randomizer via `Entrance_SetEntranceDiscovered`.

### 7.2. Snapshot Completo do Time (`REQUEST_TEAM_STATE` / `UPDATE_TEAM_STATE`)
Quando um jogador conecta com save carregado, carrega um arquivo ou salva o jogo (ou clica em *Request Team State* no menu), ocorre uma sincronização completa de estado ([`RequestTeamState.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/RequestTeamState.cpp), [`UpdateTeamState.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/UpdateTeamState.cpp)):

1. **Serialização (`SendPacket_UpdateTeamState`):** Serializa `gSaveContext` inteiro usando `to_json(json&, const SaveContext&)` ([`JsonConversions.hpp:187-213`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/JsonConversions.hpp#L187-L213)), sobrescreve as flags da cena atual com os valores vivos em `gPlayState->actorCtx.flags`, inclui o array `rando.itemLocations` (status/skipped de todos os `RC_MAX` checks) e limpa a fila do servidor (`payload["queue"] = json::array()`).
2. **Merge inteligente (`HandlePacket_UpdateTeamState` — [`UpdateTeamState.cpp:121-315`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/UpdateTeamState.cpp#L121-L315)):**
   * Aplica vida máxima, magia, defesa dupla, espada Biggoron e dados de quest (incluindo Silver Rupees e Triforce Pieces do Randomizer).
   * Para as 124 cenas em `sceneFlags`, aplica máscaras preservando localmente as flags de Water Temple, Forest Temple e Ganon's Tower Collapse ([`UpdateTeamState.cpp:148-177`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/UpdateTeamState.cpp#L148-L177)).
   * Faz **OR bit a bit (`|=`)** em `eventChkInf`, `itemGetInf`, `infTable` (pulando a última linha para não sobrescrever *swordless*), `randomizerInf` e `gsFlags` — garantindo que progresso já feito localmente nunca seja perdido.
   * Preserva o conteúdo local das garrafas (exceto Ruto's Letter) e munição local não-zero (exceto Magic Beans).
   * Por fim, se o servidor enviou pacotes pendentes em `payload["queue"]`, eles são reinseridos em `incomingPacketQueue` para serem reproduzidos em ordem no próximo frame ([`UpdateTeamState.cpp:307-313`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/UpdateTeamState.cpp#L307-L313)).

---

## 8. PvP (`DAMAGE_PLAYER`) e Teleporte (`REQUEST_TELEPORT` / `TELEPORT_TO`)

### 8.1. PvP
* Em [`DummyPlayer.cpp:14-47`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/DummyPlayer.cpp#L14-L47), `DummyPlayerDamageTable` mapeia cada tipo de arma do jogo (Deku Nut, Bombas, Flechas de Fogo/Gelo/Luz, Espadas, Martelo, Hookshot, etc.) para um valor de dano e um `DamageResponse` (`STUN`, `FIRE`, `NORMAL`, `FROZEN`, `ELECTRIFIED`, `KNOCKBACK_LARGE`).
* Em [`DummyPlayer.cpp:177-220`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/DummyPlayer.cpp#L177-L220), se o PvP estiver habilitado (e permitido pelo `pvpMode` vs `teamId`), o `DummyPlayer` habilita Z-Targeting e registra seu cilindro no `CollisionCheck` (`SetOC`, `SetAC`, `SetAT`).
* Quando o atacante detecta `player->cylinder.base.acFlags & AC_HIT && player->invincibilityTimer == 0`, envia [`SendPacket_DamagePlayer`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/DamagePlayer.cpp#L16-L28) com `damageEffect` e `damage`.
* O alvo recebe em [`HandlePacket_DamagePlayer`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/DamagePlayer.cpp#L30-L64): ignora se estiver em cutscene/pegando item, escala o dano (`damage * 8`), aplica efeitos de fogo ou congelamento/stun e chama a função interna de reação de dano do Link `func_80837C0C` com o ângulo (`Actor_WorldYawTowardActor`) vindo do atacante.

### 8.2. Teleporte entre Jogadores
O teleporte é um protocolo em 2 passos:
1. O solicitante valida as regras em [`Anchor::CanTeleportTo`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/RequestTeleport.cpp#L34-L90) (checando `teleportMode`, time, lista de cenas problemáticas como Grottos/Market/Temple of Time Exterior e restrições de idade como Hyrule Castle / Ganon's Castle) e envia `REQUEST_TELEPORT`.
2. O jogador destino responde com [`SendPacket_TeleportTo`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/TeleportTo.cpp#L17-L32) contendo seu `entranceIndex`, `roomIndex` e `posRot`.
3. O solicitante recebe em [`HandlePacket_TeleportTo`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/TeleportTo.cpp#L34-L64) e reutiliza o mecanismo nativo de *void-out respawn* do jogo (`gSaveContext.respawn[RESPAWN_MODE_DOWN]`, `respawnFlag = 1`, `transitionType = TRANS_TYPE_INSTANT`) para cair exatamente na posição do colega, registrando um hook único em `VB_INFLICT_VOID_DAMAGE` que se auto-remove para impedir perda de vida na transição.

---

## 9. Catálogo Completo de Pacotes do Protocolo Anchor

Todos os tipos de pacote declarados em [`Anchor.h:118-140`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Anchor.h#L118-L140) e despachados em [`Anchor.cpp:130-171`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Anchor.cpp#L130-L171):

| Pacote (`type`) | Direção / Escopo | Fila Offline | Arquivo |
|---|---|---|---|
| `HANDSHAKE` | Cliente → Servidor (ao conectar) | Não | [`Handshake.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/Handshake.cpp) |
| `ALL_CLIENT_STATE` | Servidor → Todos (entrada/saída de clientes) | Não | [`AllClientState.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/AllClientState.cpp) |
| `UPDATE_CLIENT_STATE` | Cliente → Sala (mudança de cena/save) | Não | [`UpdateClientState.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/UpdateClientState.cpp) |
| `UPDATE_ROOM_STATE` | Dono da sala ↔ Sala (configurações) | Não | [`UpdateRoomState.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/UpdateRoomState.cpp) |
| `PLAYER_UPDATE` | Cliente → Clientes na mesma cena (todo frame) | Não | [`PlayerUpdate.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/PlayerUpdate.cpp) |
| `PLAYER_SFX` | Cliente → Clientes na mesma cena | Não | [`PlayerSfx.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/PlayerSfx.cpp) |
| `OCARINA_SFX` | Cliente → Clientes na mesma cena | Não | [`OcarinaSfx.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/OcarinaSfx.cpp) |
| `DAMAGE_PLAYER` | Cliente → `targetClientId` (PvP) | Não | [`DamagePlayer.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/DamagePlayer.cpp) |
| `REQUEST_TELEPORT` | Cliente → `targetClientId` | Não | [`RequestTeleport.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/RequestTeleport.cpp) |
| `TELEPORT_TO` | Cliente → `targetClientId` | Não | [`TeleportTo.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/TeleportTo.cpp) |
| `GIVE_ITEM` | Cliente → `targetTeamId` | **Sim** | [`GiveItem.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/GiveItem.cpp) |
| `SET_FLAG` | Cliente → `targetTeamId` | **Sim** | [`SetFlag.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/SetFlag.cpp) |
| `UNSET_FLAG` | Cliente → `targetTeamId` | **Sim** | [`UnsetFlag.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/UnsetFlag.cpp) |
| `UPDATE_DUNGEON_ITEMS` | Cliente → `targetTeamId` | **Sim** | [`UpdateDungeonItems.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/UpdateDungeonItems.cpp) |
| `UPDATE_BEANS_COUNT` | Cliente → `targetTeamId` | **Sim** | [`UpdateBeansCount.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/UpdateBeansCount.cpp) |
| `SET_CHECK_STATUS` | Cliente → `targetTeamId` (Randomizer) | **Sim** | [`SetCheckStatus.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/SetCheckStatus.cpp) |
| `ENTRANCE_DISCOVERED` | Cliente → `targetTeamId` (Randomizer) | Não | [`EntranceDiscovered.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/EntranceDiscovered.cpp) |
| `REQUEST_TEAM_STATE` | Cliente → Servidor / `targetTeamId` | Não | [`RequestTeamState.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/RequestTeamState.cpp) |
| `UPDATE_TEAM_STATE` | Cliente ↔ Servidor / `targetTeamId` | Limpa fila | [`UpdateTeamState.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/UpdateTeamState.cpp) |
| `GAME_COMPLETE` | Cliente → Sala (ao derrotar Ganon) | Não | [`GameComplete.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/GameComplete.cpp) |
| `SERVER_MESSAGE` | Servidor → Cliente (notificação) | Não | [`ServerMessage.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/ServerMessage.cpp) |
| `DISABLE_ANCHOR` | Servidor → Cliente (desativa Anchor) | Não | [`DisableAnchor.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Network/Anchor/Packets/DisableAnchor.cpp) |

---

## 10. Multiplayer Local: Ivan Co-op (`En_Partner`)

Para dois jogadores na mesma máquina, existe o modo **Ivan Co-op** em [`soh/soh/Enhancements/ExtraModes/IvanCoop.cpp`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Enhancements/ExtraModes/IvanCoop.cpp):

* **Registro dinâmico de ator:** [`AddToActorDB`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Enhancements/ExtraModes/IvanCoop.cpp#L19-L39) registra o ator customizado `ACTOR_EN_PARTNER` (`En_Partner` / `"Ivan"`) na categoria `ACTORCAT_ITEMACTION` com as flags `ACTOR_FLAG_UPDATE_CULLING_DISABLED`, `ACTOR_FLAG_DRAW_CULLING_DISABLED`, `ACTOR_FLAG_HOOKSHOT_PULLS_PLAYER` e `ACTOR_FLAG_CAN_PRESS_SWITCHES`.
* **Spawn automático:** Um hook `OnActorSpawn` para `ACTOR_PLAYER` chama `SpawnIvan()` sempre que o Link nasce na cena ([`IvanCoop.cpp:139`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Enhancements/ExtraModes/IvanCoop.cpp#L139)).
* **Patch de distância para interações:** Muitos atores do OoT (potes `ACTOR_OBJ_TSUBO`, caixas `ACTOR_OBJ_KIBAKO`, paredes explosíveis, grama, pedras, fogo azul) só habilitam seus colisores AC/OC quando `actor->xzDistToPlayer` é pequeno. O hook `ShouldActorUpdate` chama [`PatchDistIfNeeded`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Enhancements/ExtraModes/IvanCoop.cpp#L117-L129), que substitui `actor->xzDistToPlayer` pela distância até o Ivan quando este está mais próximo (com um clamp mínimo via [`ClampDist`](https://github.com/HarbourMasters/Shipwright/blob/ecf3aaf02a8090e2407075ae24ec39bebeaa2f49/soh/soh/Enhancements/ExtraModes/IvanCoop.cpp#L101-L115) para não acionar prompts de "pegar/engarrafar" no Link).
