# Viabilidade e Arquitetura de um Randomizer no PokéSoulLink

Este documento analisa a viabilidade técnica e mapeia os arquivos e sistemas do repositório que precisam ser modificados para implementar um **Randomizer de Pokémon** (mantendo os níveis originais e garantindo ataques verossímeis para cada espécie randomizada) no **PokéSoulLink** (Pokémon HeartGold / SoulSilver).

---

## 1. Veredito de Viabilidade

**Altamente viável (complexidade baixa a média).**

Como o PokéSoulLink é uma decompilação completa em C/C++ com dados estruturados em JSON, o esforço é muito menor do que em ROM hacking tradicional em binário. Além disso, o próprio motor do jogo já gera automaticamente *movesets* coerentes por *level-up* para qualquer espécie.

---

## 2. Como funcionam os ataques (Movesets)

Sempre que o jogo instancia um Pokémon com `CreateMon(...)` (`src/pokemon.c`), ele chama automaticamente `InitBoxMonMoveset(boxMon)` (`src/pokemon.c`), que:

1. Carrega o *learnset* por *level-up* da espécie informada (`LoadLevelUpLearnset_HandleAlternateForm`);
2. Preenche os 4 slots de ataque com os últimos golpes aprendidos até aquele nível.

### Consequência prática

- **Encontros selvagens, starters, gifts, estáticos e treinadores com moveset padrão (`TRTYPE_MON` / `TRTYPE_MON_ITEM`):** basta trocar `species` antes de chamar `CreateMon(...)` que o Pokémon já nasce com golpes 100% verossímeis para a sua espécie e nível.
- **Treinadores com moveset customizado (`TRTYPE_MON_MOVES` / `TRTYPE_MON_ITEM_MOVES`):** em `CreateNPCTrainerParty` (`src/trainer_data.c`), o jogo sobrescreve os 4 golpes logo após o `CreateMon` usando `MonSetMoveInSlot(mon, monSpeciesMoves[i].moves[j], j)`. Quando o randomizer estiver ativo, basta **pular esse loop de sobrescrita**, mantendo o moveset padrão gerado pelo `CreateMon`.

---

## 3. Abordagens Arquiteturais

Existem duas formas principais de implementar o randomizer:

### Opção A — Randomizer em Runtime (em C, dentro da ROM) *(Recomendada)*

Um novo módulo (`src/randomizer.c` / `include/randomizer.h`) implementa uma função determinística de mapeamento baseada em uma `seed`:

```c
u16 Randomizer_MapSpecies(u32 seed, RandomizerContext ctx, u32 contextId, u8 slot, u16 origSpecies);
```

- **Vantagens:**
  - Não exige recompilar a ROM para cada nova run;
  - Integra-se naturalmente ao SoulLink: a `seed` e as flags de configuração podem ser persistidas no chunk extra de save do SoulLink (`SOULLINK_EXTRA_SAVE_CHUNK_ID` em `include/soullink.h`) e, opcionalmente, sincronizadas ou derivadas da sala entre os dois jogadores;
  - Permite escolher modos de mapeamento: **1:1 global** (toda ocorrência da espécie X vira Y) ou **por contexto/slot** (cada rota/treinador sorteia independentemente de forma determinística).
- **Desvantagens:**
  - Exige interceptar os pontos de criação de Pokémon no código C (mapeados na seção 4).

### Opção B — Randomizer em Build-time (script Python)

Um script modifica os JSONs de dados antes do build (`make COMPARE=0`):

- `files/fielddata/encountdata/gs_enc_data.json` (encontros selvagens);
- `files/poketool/trainer/trainers.json` (times dos treinadores, removendo movesets customizados ou convertendo `TRTYPE_MON_MOVES` → `TRTYPE_MON` e `TRTYPE_MON_ITEM_MOVES` → `TRTYPE_MON_ITEM`).

- **Vantagens:** rápido para prototipar encontros selvagens e treinadores.
- **Desvantagens:** exige recompilar a ROM a cada seed nova e ainda precisa de alterações em C/scripts para starters, gifts, estáticos e roamers.

---

## 4. Pontos do Código a Modificar (Abordagem em Runtime)

### 4.1. Módulo Central do Randomizer (novo)

- **Arquivos:** `include/randomizer.h`, `src/randomizer.c`
- **Responsabilidades:**
  - Gerar espécies válidas no intervalo `1..493` (`SPECIES_BULBASAUR`..`SPECIES_ARCEUS`), excluindo `SPECIES_NONE` (`0`), `SPECIES_EGG` (`494`) e `SPECIES_BAD_EGG` (`495`);
  - Opcional: balanceamento por **BST semelhante** (*similar strength*) usando `GetMonBaseStat(...)`;
  - Opcional: filtros para excluir lendários, Shedinja (Wonder Guard) ou espécies de *learnset* muito limitado no início do jogo (Ditto, Unown, Smeargle, Wobbuffet, Magikarp).

### 4.2. Encontros Selvagens

- **Arquivo principal:** `src/field/encounter_check.c`
  - Interceptar a espécie escolhida para encontros de grama, surf, pesca, Rock Smash, Headbutt, Swarms e Hoenn/Sinnoh Sounds, mantendo intacto o nível calculado pelo slot.
- **Arquivos opcionais (áreas especiais):**
  - `src/safari_zone_encounters.c` (Safari Zone);
  - `src/overlay_bug_contest.c` (Bug-Catching Contest).

### 4.3. Treinadores NPC (todos, incluindo Rival, Líderes de Ginásio, Elite 4 e Red)

- **Arquivo:** `src/trainer_data.c` — função `CreateNPCTrainerParty`
- **Alterações necessárias:**
  - Substituir `species` pelo resultado do randomizer e forçar `form = 0` (evitando passar formas alternativas inválidas para a nova espécie);
  - Nos cases `TRTYPE_MON_MOVES` e `TRTYPE_MON_ITEM_MOVES`, não executar o loop `MonSetMoveInSlot(...)` para preservar os golpes de *level-up* gerados por `CreateMon`;
  - Limpar ou validar `genderAbilityOverride` contra o *gender ratio* da nova espécie.

### 4.4. Starters (Iniciais)

- **Arquivos:**
  - `src/choose_starter.c` (`CreateStarter`): substituir o array `{ SPECIES_CHIKORITA, SPECIES_CYNDAQUIL, SPECIES_TOTODILE }`;
  - `src/choose_starter_app.c` (`sSpecies[]`): **ponto de atenção** — a tela 3D da máquina do Prof. Elm mantém um segundo array *hardcoded* próprio para renderizar sprites e textos; ambos devem consultar o mesmo mapeamento do randomizer.

### 4.5. Encontros Estáticos e Lendários

- **Arquivo:** `src/encounter.c` — funções `SetupAndStartWildBattle` e `SetupAndStartFatefulWildBattle`
- **Alteração:** trocar `species` antes de chamar `FieldSystem_GenerateSingleWildPokemon` (cobre Sudowoodo, Red Gyarados, Snorlax, Lugia, Ho-Oh, etc.).
- *Nota:* o sprite no overworld permanecerá sendo o original a menos que os eventos/objetos dos mapas também sejam alterados, mas a batalha, captura e status já serão da espécie randomizada.

### 4.6. Gifts e Ovos

- **Arquivo:** `src/script_pokemon_util.c` — funções `GiveMon` e `GiveEgg`
- **Alteração:** substituir `species` (e zerar `form` / `ability` fixos quando aplicável), cobrindo Togepi, Eevee, Tyrogue, Shuckle, Dratini, ovos do Primo, etc.

### 4.7. Roamers (Raikou, Entei, Latias/Latios)

- **Arquivos:** `src/field_roamer.c` e `src/field/encounter_check.c`
- **Ponto de atenção:** `SpeciesToRoamerIdx` (`src/field_roamer.c`) faz `switch` na espécie original com `GF_ASSERT(FALSE)`. Portanto, o armazenamento do roamer deve preservar o `roamer_idx` original, aplicando a substituição da espécie apenas na montagem da batalha (`initRoamingWildmon` em `src/field/encounter_check.c`).

### 4.8. Trocas In-Game (Opcional)

- **Arquivo:** `src/npc_trade.c`
- **Ponto de atenção:** preservar o Spearow **Kenya** (`NPC_TRADE_KENYA_SPEAROW`), pois há lógica específica vinculada ao item *Mail* e à devolução do Pokémon.

### 4.9. Persistência da Seed e Integração com o SoulLink

- **Arquivos:** `include/soullink.h`, `src/soullink.c`
- **Alterações:**
  - Adicionar `u32 randomizerSeed` e `u16 randomizerFlags` à estrutura salva no chunk extra (`SOULLINK_EXTRA_SAVE_CHUNK_ID`), incrementando `SOULLINK_SAVE_VERSION`;
  - Definir o fluxo de ativação/escolha da seed (ex.: gerada no *New Game*, configurada via opções/menu ou definida pela bridge/sala do SoulLink).

---

## 5. Pontos de Atenção (Gotchas)

1. **Taxa de captura (*catch rate*) no início do jogo:** em um SoulLink Nuzlocke, encontrar um lendário nível 3 na Rota 29 com *catch rate* 3 e apenas 5 Poké Balls quase garante falha de captura. Recomenda-se oferecer uma opção para banir lendários em encontros comuns ou aplicar um piso mínimo de *catch rate* quando o randomizer estiver ativo.
2. **Tutorial de captura e scripts específicos:** não randomizar a batalha de tutorial da Lyra/Ethan nem Pokémon exigidos por scripts de entrega (como o Kenya).
3. **National Dex:** o motor de HGSS suporta capturar, batalhar e evoluir qualquer Pokémon de `1..493` antes de desbloquear a National Dex sem travar; as entradas simplesmente ficam ocultas na Johto Dex até o desbloqueio da National Dex.
4. **Formas alternativas:** sempre normalizar `form = 0` ao randomizar (a menos que a espécie sorteada seja explicitamente uma que exija tratamento de forma, como Unown).

---

## 6. Roadmap Sugerido

1. **Fase 1 (MVP):** criar `src/randomizer.c` com seed fixa/gerada no *New Game* e integrar em encontros selvagens (`src/field/encounter_check.c`), treinadores (`src/trainer_data.c`), starters (`src/choose_starter.c` + `src/choose_starter_app.c`), estáticos (`src/encounter.c`) e gifts (`src/script_pokemon_util.c`).
2. **Fase 2 (SoulLink & Persistência):** salvar `randomizerSeed` e `randomizerFlags` no save do SoulLink (`include/soullink.h` / `src/soullink.c`) e definir como os jogadores ativam/compartilham a seed.
3. **Fase 3 (Polimento):** adicionar balanceamento por BST similar, regras de lendários/*catch rate*, Safari Zone, Bug-Catching Contest e Roamers.
