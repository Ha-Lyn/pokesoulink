# PokéSoulLink — Soul Link Nuzlocke para Pokémon HeartGold & SoulSilver

> **Idioma:** [English](README.md) | Português (BR)

**PokéSoulLink** é um mod para jogar **Soul Link Nuzlocke** em Pokémon HeartGold e SoulSilver: dois jogadores percorrem Johto e Kanto ao mesmo tempo, cada um no seu jogo, com as duas jornadas ligadas entre si.

## O que é um Soul Link Nuzlocke?

O Soul Link é uma versão do desafio Nuzlocke para dois jogadores. Valem as regras normais do Nuzlocke (só se pode capturar o primeiro encontro de cada rota, e um Pokémon que desmaia é considerado morto), e mais estas:

- **Os encontros são ligados por rota.** Os primeiros Pokémon que cada jogador captura em uma rota viram parceiros *soul-linked*.
- **Falhas de captura são compartilhadas.** Se um jogador não conseguir capturar o encontro de uma rota, o outro precisa guardar no PC ou soltar o seu dessa rota também.
- **Mortes são compartilhadas.** Quando um Pokémon desmaia, o parceiro ligado a ele no outro time também precisa ir para o PC ou ser solto.
- **O PC é compartilhado.** Quando um Pokémon vai para o PC, o parceiro dele também vai.
- **Regra opcional comum:** nenhum Pokémon dos dois times pode ter o mesmo tipo primário.

Regras completas (em inglês): [Nuzlocke University — Soul Link Nuzlocke Rules](https://nuzlockeuniversity.ca/nuzlocke-variants/soul-link-nuzlocke-rules/).

## O que o mod faz

- **Registra dentro do jogo todos os seus Pokémon:** capturas, desmaios (registrados no instante em que o HP chega a 0 na batalha), idas e voltas do PC, solturas e o local onde cada Pokémon foi encontrado.
- **Sincroniza esse estado com o parceiro em tempo real** por meio de um pequeno relay TCP e de uma bridge no PC que lê a memória do emulador. Dá para acompanhar ao vivo o time do parceiro e o estado de cada Pokémon ligado.
- **Continua funcionando quando a conexão cai.** Os eventos ficam numa fila local, são gravados no `.sav` e reenviados quando o parceiro reconecta.
- **Roda em emuladores de DS comuns** (melonDS, DeSmuME, BizHawk), e as ferramentas de PC só precisam de Python 3.10+, sem pacotes extras.
- **Randomizer opcional embutido:** compile com `RANDOMIZER=1` para randomizar encontros selvagens (incluindo Safari Zone e Bug-Catching Contest), treinadores NPC, iniciais (com textos dinâmicos na máquina do Prof. Elm), estáticos, roamers, gifts e ovos — mantendo os níveis originais e movesets por *level-up*. Compile com `RANDOMIZER_ITEMS=1` (independente ou combinado com `RANDOMIZER=1`) para randomizar Item Balls visíveis e Hidden Items espalhados pelo mapa, preservando HMs e Key Items. Configure a seed e as regras via `[randomizer]` em `soullink.toml` ou flags da CLI — veja [INSTALL.md](INSTALL.md#randomizer) e [tools/soullink/README.md](tools/soullink/README.md).

> 🚧 **Em desenvolvimento:** por enquanto o mod registra e compartilha o estado das duas jornadas, e os próprios jogadores aplicam as regras (guardar ou soltar o parceiro ligado). A aplicação automática das regras do Soul Link dentro do jogo está em desenvolvimento.

## Como começar

1. **Compile a ROM:** siga o [INSTALL.md](INSTALL.md) (`make COMPARE=0`, ou `make COMPARE=0 RANDOMIZER=1` para ativar o randomizer embutido; no macOS, use `./scripts/build.sh COMPARE=0 [RANDOMIZER=1]`).
2. **Conecte os dois jogos e acompanhe a jornada ao vivo:** siga o tutorial
   - 🇧🇷 [Como Configurar a Conexão SoulLink e Acompanhar em Tempo Real](docs/soulink/tutorial-conexao-e-monitoramento.md)
   - 🇺🇸 [Setting Up the SoulLink Connection and Live Monitoring](docs/soulink/connection-and-monitoring-tutorial.md)
3. **Referência do relay e da bridge** (opções, backends, testes): [tools/soullink/README.md](tools/soullink/README.md)

## Sobre este repositório

O PokéSoulLink nasceu como um fork do **[ctrl-cheeb-del/pokeheartgold](https://github.com/ctrl-cheeb-del/pokeheartgold)**, uma decompilação completa de Pokémon HeartGold e SoulSilver. O mod de Soul Link é construído em cima dessa decompilação.

**Sem vínculo com o pret.**

Esse projeto, por sua vez, é um fork do [pokeheartgold do pret](https://github.com/pret/pokeheartgold), e todo o ferramental original é deles. O pret não aceita código gerado por IA e não quer ser associado a este projeto, então não envie nada daqui para o upstream nem os incomode com isso; mantenha tudo aqui.

Totalmente decompilado: tudo está em C/C++ e as duas ROMs são reproduzidas byte a byte. Feito com agentes de LLM.

[![Treemap de cobertura por linguagem do código-fonte](docs/progress/treemap.svg)](INSTALL.md#progress-reports)

A base sem modificações gera as seguintes ROMs:

* **pokeheartgold.us.nds** `sha1: 4fcded0e2713dc03929845de631d0932ea2b5a37`
* **pokesoulsilver.us.nds** `sha1: f8dc38ea20c17541a43b58c5e6d18c1732c7e582`
