# Contributing

Loose guidelines for contributing to PokéSoulLink. ALL PERSONS OPENING PULL REQUESTS TO THIS REPOSITORY AGREE TO ABIDE BY THEM.

Do not send anything from this repository to [pret](https://github.com/pret/pokeheartgold) (see the [README](README.md#about-this-repository)).

## Getting started

- Build the ROM: [INSTALL.md](INSTALL.md). Use `make COMPARE=0` for the mod.
- Connect two games: [connection and monitoring tutorial](docs/soulink/connection-and-monitoring-tutorial.md) ([Português](docs/soulink/tutorial-conexao-e-monitoramento.md)).
- Relay and bridge: [tools/soullink/README.md](tools/soullink/README.md).

## Tests

CI runs these on every pull request:

```sh
python3 -m unittest discover -s tools/soullink
python3 -m unittest discover -s tools/progress
```

Some end-to-end tests are silently skipped without Lua 5.4 installed.

## Code formatting

C/C++ is currently formatted with `clang-format`; run `./format.sh` before opening a pull request.
