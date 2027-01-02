import LinkedHandhelds from "./LinkedHandhelds";
import Setup from "./Setup";
import ThemeToggle from "./ThemeToggle";

const REPO = "https://github.com/Ha-Lyn/pokesoulink";
const DOCS = `${REPO}/blob/main`;

const RULES = [
  ["You both catch a Pokémon", "The two become partners. Starters pair first, and later catches pair in the order you make them."],
  ["Your Pokémon faints", "Its partner is released from the other player's party or PC. If they are in a battle, it happens when the battle ends."],
  ["You knock out or run from a route's first encounter", "If your partner caught theirs on that route, it is released.", "linked_encounters"],
  ["You catch a second Pokémon on the same route", "The extra catch is released. This one needs linked encounters on.", "delete_extra_route_catches"],
  ["You move a linked Pokémon between party and PC", "Your partner's game makes the same move.", "linked_party"],
];

const SHUFFLED = [
  ["Wild encounters", "Including the Safari Zone and the Bug-Catching Contest"],
  ["Trainers", "Every NPC team, with the original levels"],
  ["Starters", "Elm's machine describes what you actually get"],
  ["Gifts and eggs", "Plus static encounters and roamers"],
  ["Field items", "Item Balls and hidden items. HMs and Key Items stay put"],
];

const FAQ = [
  ["Can I download a ready-made ROM?", "No. The project shares source code only, so each player builds their own ROM."],
  ["Can we start from saves we already have?", "Start fresh if you can. When two existing teams link for the first time, their Pokémon are paired at random and any left without a partner are permanently released. Back up your saves first."],
  ["Can we test it with one save file?", "No. The relay tells players apart by Trainer ID, so two copies of one save look like the same player. Use two separate saves."],
  ["Which rules are still up to us?", "Nicknames and the optional rule against sharing primary types. The route rules are up to you as well unless you switch them on."],
  ["Does it run on a real DS?", "The link needs an emulator, because the bridge exchanges data through the emulator's memory."],
  ["Can I show my partner's team on stream?", "Yes. The bridge can write both teams to a JSON file that updates live, ready for your own overlay. That file can include the room code, so keep the raw contents off screen."],
];

export default function Home() {
  return (
    <>
      <header className="hero" id="top">
        <nav aria-label="Main">
          <a className="brand" href="#top">PokéSoulLink</a>
          <a href="#rules">Rules</a>
          <a href="#connection">Connection</a>
          <a href="#randomizer">Randomizer</a>
          <a href="#setup">Setup</a>
          <a href={REPO}>GitHub</a>
          <ThemeToggle />
        </nav>
        <LinkedHandhelds>
          <h1>When your Pokémon faints, your partner loses one too</h1>
          <p>
            PokéSoulLink is a free mod for Pokémon HeartGold and SoulSilver. It links two Nuzlocke runs
            over the network and applies the consequences inside the game.
          </p>
          <div className="actions">
            <a className="primary" href="#setup">Set up a run</a>
            <a href={REPO}>See the source</a>
          </div>
        </LinkedHandhelds>
      </header>

      <main>
        <section className="band rules" id="rules">
          <div className="intro">
            <h2>The game keeps the rules</h2>
            <p>
              A Soul Link is a Nuzlocke for two: catch only the first encounter on each route, treat a faint
              as death, and share every loss. Linking and shared deaths are always on. The other rules are
              switches you set in <code>soullink.toml</code>.
            </p>
          </div>
          <dl>
            {RULES.map(([when, then, key]) => (
              <div key={when}>
                <dt>{when}</dt>
                <dd>
                  {then}
                  <span>{key ? <>Optional: <code>{key}</code></> : "Always on"}</span>
                </dd>
              </div>
            ))}
          </dl>
        </section>

        <section className="band connection" id="connection">
          <div className="intro">
            <h2>A dropped connection doesn't end the run</h2>
            <p>
              Keep playing. Up to 32 events wait in a queue that is written to your save file when you save,
              then replay in order when your partner is back.
            </p>
          </div>
          <ol className="route" aria-label="How data travels between the two games">
            <li className="g"><b>Your emulator</b>The ROM records catches, faints and box moves</li>
            <li className="g"><b>Your bridge</b>A Python script reads the emulator's memory</li>
            <li className="r"><b>Relay</b>Passes messages inside your private room</li>
            <li className="s"><b>Their bridge</b>Writes your events into their game</li>
            <li className="s"><b>Their emulator</b>The ROM applies the result</li>
          </ol>
          <div className="log">
            <p>
              Run the bridge with <code>--inspect</code> to watch every message as it happens. The PC tools
              need Python 3.11 or newer and no extra packages.
            </p>
            <pre tabIndex={0}>{`[RX] RELAY_STATUS seq=2 relay=1 partnerOnline=1 peers=2
[RX] HANDSHAKE seq=2 room='johto-duo' trainer='GOLD' ...
[RX] MON_EVENT seq=17 event=FAINTED evSeq=1 ... [DEAD]
[TX] ACK seq=15 ackedEventSeq=1 partnerRev=0`}</pre>
          </div>
        </section>

        <section className="band randomizer" id="randomizer">
          <div className="intro">
            <h2>Shuffle Johto and Kanto with one seed</h2>
            <p>
              The randomizer is built into the ROM and off by default. Turn it on when you build. Both
              players share a seed unless you choose separate ones.
            </p>
            <pre tabIndex={0}>{`make COMPARE=0 RANDOMIZER=1 RANDOMIZER_ITEMS=1`}</pre>
            <p>
              By default, replacements have similar base stats and catch rates never fall below 45. You can
              also ban legendaries and awkward early picks such as Shedinja and Ditto.{" "}
              <a href={`${DOCS}/INSTALL.md#randomizer`}>All randomizer options</a>
            </p>
          </div>
          <ul>
            {SHUFFLED.map(([name, detail]) => (
              <li key={name}><b>{name}</b>{detail}</li>
            ))}
          </ul>
        </section>

        <section className="band setup" id="setup">
          <div className="intro">
            <h2>Set up a run</h2>
            <p>
              You'll need some comfort with a terminal.
              The <a href={`${DOCS}/docs/soulink/connection-and-monitoring-tutorial.md`}>full tutorial</a> is
              also available <a href={`${DOCS}/docs/soulink/tutorial-conexao-e-monitoramento.md`} hrefLang="pt-BR">in Portuguese</a>.
            </p>
          </div>
          <Setup />
        </section>

        <section className="band faq" id="faq">
          <h2>Before you start</h2>
          <div>
            {FAQ.map(([q, a]) => (
              <details key={q}>
                <summary>{q}</summary>
                <p>{a}</p>
              </details>
            ))}
          </div>
        </section>
      </main>

      <footer>
        <div>
          <h2>Help build it</h2>
          <p>Report a bug, suggest a rule or send a pull request.</p>
          <div className="actions">
            <a className="primary" href={`${REPO}/issues`}>Open an issue</a>
            <a href={`${DOCS}/CONTRIBUTING.md`}>Contributing guide</a>
          </div>
        </div>
        <div>
          <p>
            Built with LLM agents on <a href="https://github.com/ctrl-cheeb-del/pokeheartgold">ctrl-cheeb-del's
            decompilation</a>, a fork of <a href="https://github.com/pret/pokeheartgold">pret's pokeheartgold</a>.
            PokéSoulLink isn't affiliated with pret, so please keep issues and patches in this repository.
          </p>
          <p>
            This is an unofficial fan project, not affiliated with or endorsed by Nintendo, Game Freak,
            Creatures or The Pokémon Company. Pokémon and its names are trademarks of their owners.
          </p>
        </div>
      </footer>
    </>
  );
}
