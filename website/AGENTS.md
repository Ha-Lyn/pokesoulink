# PokéSoulLink website

Single-page landing site for the mod. Next.js App Router, plain JavaScript, one global stylesheet,
no UI libraries. `next build` exports static files to `out/`, so nothing may depend on a server.

## Commands

```sh
npm install
npm run dev     # http://localhost:3000
npm run build   # must pass before you finish; there is no test suite or linter here
```

## Files

| File | What it holds |
| --- | --- |
| `app/page.js` | Page sections and their copy (`RULES`, `SHUFFLED`, `FAQ`) |
| `app/LinkedHandhelds.js` | Hero demo: two consoles, the party pairs and the faint/release state |
| `app/Setup.js` | Setup steps and commands per operating system |
| `app/ThemeToggle.js` | Light/dark button |
| `app/layout.js` | Metadata, fonts and the inline script that sets the theme before first paint |
| `app/globals.css` | All styles; color tokens are at the top |
| `app/sprites/` | Party icons, 32x64 with two 32x32 frames stacked |

## Copy

- All site text is in English.
- Check every claim about the mod against the code, not only the docs. The root `README.md` still says
  automatic rules are in development, but `src/soullink.c` already pairs Pokémon and releases the partner of
  one that faints. The optional rules are in `[rules]` in `tools/soullink/soullink.example.toml`.
- Commands in `Setup.js` come from `INSTALL.md` and `docs/soulink/`. Update them together.
- Say Python 3.11+, because reading `soullink.toml` needs `tomllib`.
- Never offer or link to a ROM, the Metrowerks compiler or the Nitro SDK.
- Keep the footer notices: unofficial fan project, and no affiliation with pret.

## Design

- Gold is player one and HeartGold, silver is player two and SoulSilver, and red is the link between them.
- Use the tokens (`--gold`, `--silver`, `--ink`, `--paper`, `--deep`, `--cord`, `--focus`) and check both themes.
  The consoles keep the same colors in both.
- The theme follows the system until the visitor picks one, which is saved in `localStorage.theme`.
- Consoles are drawn to DS Lite scale. Size their parts in `--mm` (one real millimetre), not pixels. Each half
  is 133 x 73.9 mm, the screens are 61 x 45.7 mm and the gap between them is 21 mm.
- Check widths of 320, 768 and 1280 px: no sideways scroll and no clipped names on the consoles. Consoles stack
  below 768 px and sit beside the headline above 1180 px.
- Keep text at 13px or larger, except decorative button labels and console names on very narrow phones. Keep focus visible
  and `prefers-reduced-motion` respected.

## Sprites

- Source: `files/poketool/icongra/poke_icon/poke_icon_<dex + 7, 8 digits>.png` in this repository. Those PNGs need
  the right palette: take the number from `sPokemonPalNoBySpeciesAndForm` in `src/pokemon_icon_idx.c`, then that row
  of 16 colors in `poke_icon_00000000.pal`. Color 0 is transparent.
- The hover animation copies the party menu in `src/party_menu_sprites.c`: 4 ticks per frame at 30 fps, 3px up and
  then 1px down.
- Import sprites from `app/sprites/` instead of using `/public` URLs, so they still load under a `basePath`.

## Gotchas

- `darkreader-lock` and `suppressHydrationWarning` in `layout.js` are deliberate. Dark Reader recolors the art and
  causes hydration warnings, and the theme script changes `<html>` before React loads.
- Hosting under a subpath, such as GitHub Pages, needs `basePath` in `next.config.mjs`.
- There is no social preview image yet; it needs the final domain.

<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

<!-- BEGIN:nextjs-agent-upgrade -->

## Next.js upgrade reminders

Upgrade reminders emitted by this project's installed Next.js CLI during `next dev` or `next build` are part of the `experimental.agentUpgrade` workflow. Follow these reminders' instructions while respecting user instructions declining upgrades.

<!-- END:nextjs-agent-upgrade -->
