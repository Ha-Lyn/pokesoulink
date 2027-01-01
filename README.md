# PokéSoulLink — Soul Link Nuzlocke for Pokémon HeartGold & SoulSilver

> **Language:** English | [Português (BR)](README.pt-BR.md)

**PokéSoulLink** is a mod for playing a **Soul Link Nuzlocke** in Pokémon HeartGold and SoulSilver: two players go through Johto and Kanto at the same time, each in their own game, and their runs are tied together.

## What is a Soul Link Nuzlocke?

A Soul Link is a two-player version of the Nuzlocke challenge. The usual Nuzlocke rules apply (you may only catch the first encounter on each route, and a Pokémon that faints counts as dead), plus these:

- **Encounters are linked by route.** The first Pokémon each player catches on a route become *soul-linked* partners.
- **Failed catches are shared.** If one player fails to catch the encounter on a route, the other player must box or release theirs from that route too.
- **Deaths are shared.** When a Pokémon faints, its linked partner on the other team must also be boxed or released.
- **Boxing is shared.** When a Pokémon goes to the PC, its partner goes to the PC too.
- **Common optional rule:** no two Pokémon across both teams may share a primary type.

Full rules: [Nuzlocke University — Soul Link Nuzlocke Rules](https://nuzlockeuniversity.ca/nuzlocke-variants/soul-link-nuzlocke-rules/).

## What the mod does

- **Tracks every Pokémon you own inside the game:** catches, faints (recorded the moment HP hits 0 in battle), moves to and from the PC, releases, and where each Pokémon was met.
- **Syncs that state with your partner in real time** through a small TCP relay and a PC-side bridge that reads the emulator's memory. You can watch your partner's party and the state of every linked Pokémon live.
- **Keeps working when the connection drops.** Events queue up locally, are saved in the `.sav`, and are replayed when your partner reconnects.
- **Runs on ordinary DS emulators** (melonDS, DeSmuME, BizHawk), and the PC tools only need Python 3.10+, with no extra packages.
- **Optional built-in Randomizer:** compile with `RANDOMIZER=1` to randomize wild encounters (including Safari Zone and Bug-Catching Contest), NPC trainers, starters (with dynamic Elm machine text), static encounters, roamers, gifts, and eggs — keeping original levels and level-up movesets. Compile with `RANDOMIZER_ITEMS=1` (independently or combined with `RANDOMIZER=1`) to randomize overworld Item Balls and Hidden Items while preserving HMs and Key Items. Configure seed and rules via `[randomizer]` in `soullink.toml` or CLI flags — see [INSTALL.md](INSTALL.md#randomizer).

> 🚧 **In development:** for now the mod tracks and shares the state of both runs, and the players apply the rules themselves (boxing or releasing the linked partner). Applying the Soul Link rules automatically inside the game is in development.

## Getting started

1. **Build the ROM:** follow [INSTALL.md](INSTALL.md) (`make COMPARE=0`, or `make COMPARE=0 RANDOMIZER=1` to enable the built-in randomizer; on macOS, use `./scripts/build.sh COMPARE=0 [RANDOMIZER=1]`).
2. **Connect the two games and follow the run live:** follow the tutorial
   - 🇺🇸 [Setting Up the SoulLink Connection and Live Monitoring](docs/soulink/connection-and-monitoring-tutorial.md)
   - 🇧🇷 [Como Configurar a Conexão SoulLink e Acompanhar em Tempo Real](docs/soulink/tutorial-conexao-e-monitoramento.md)
3. **Relay and bridge reference** (options, backends, tests): [tools/soullink/README.md](tools/soullink/README.md)

## About this repository

PokéSoulLink started as a fork of **[ctrl-cheeb-del/pokeheartgold](https://github.com/ctrl-cheeb-del/pokeheartgold)**, a full decompilation of Pokémon HeartGold and SoulSilver. The Soul Link mod is built on top of that decompilation.

**Not affiliated with pret.**

That project is itself a fork of [pret's pokeheartgold](https://github.com/pret/pokeheartgold), and the original tooling is all theirs. pret doesn't accept AI-generated code and doesn't want to be associated with this, so don't send anything from here upstream or bother them about it; keep everything here.

Fully decompiled: everything's C/C++ and both ROMs build byte-for-byte. Built with LLM agents.

[![Source-language coverage treemap](docs/progress/treemap.svg)](INSTALL.md#progress-reports)

The unmodified base builds the following ROMs:

* **pokeheartgold.us.nds** `sha1: 4fcded0e2713dc03929845de631d0932ea2b5a37`
* **pokesoulsilver.us.nds** `sha1: f8dc38ea20c17541a43b58c5e6d18c1732c7e582`
