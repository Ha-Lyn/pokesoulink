"use client";

import { useState } from "react";
import cyndaquil from "./sprites/cyndaquil.png";
import gastly from "./sprites/gastly.png";
import geodude from "./sprites/geodude.png";
import pidgey from "./sprites/pidgey.png";
import rattata from "./sprites/rattata.png";
import sentret from "./sprites/sentret.png";
import totodile from "./sprites/totodile.png";
import zubat from "./sprites/zubat.png";

const PAIRS = [
  { met: "Starter", gold: ["Cyndaquil", 14, cyndaquil], silver: ["Totodile", 15, totodile] },
  { met: "Route 29", gold: ["Sentret", 9, sentret], silver: ["Pidgey", 11, pidgey] },
  { met: "Sprout Tower", gold: ["Gastly", 12, gastly], silver: ["Rattata", 12, rattata] },
  { met: "Union Cave", gold: ["Geodude", 13, geodude], silver: ["Zubat", 13, zubat] },
];
const CORD =
  "M0 30C80 30 110 82 170 64 218 48 228 8 200 8S182 48 230 64C290 82 320 30 400 30";
// Maps a pair's index to the side whose Pokémon fainted.
const START = { 1: "gold" };

function DayScene() {
  return (
    <svg viewBox="0 -42 256 192" aria-hidden="true">
      <defs>
        <linearGradient id="day" x2="0" y2="1">
          <stop stopColor="#f58f5b" />
          <stop offset="1" stopColor="#ffdf94" />
        </linearGradient>
      </defs>
      <path fill="url(#day)" d="M0-42h256v192H0z" />
      <circle cx="74" cy="66" r="25" fill="#fff3c9" />
      <path fill="#dd7d5c" d="M0 100C40 66 78 76 116 94s88-30 140-12v68H0z" />
      <g fill="#6f2c3f">
        <path d="M172 104h34V50h-34zM188 14h3v14h-3z" />
        <path d="M158 54q20-6 31-27 11 21 31 27zM155 77q20-5 24-13h20q4 8 24 13zM151 102q22-6 26-15h24q4 9 26 15z" />
      </g>
      <path fill="#4a1c33" d="M189 27q11 21 31 27h-31zM189 64h10q4 8 24 13h-34zM189 87h12q4 9 26 15h-38z" />
      <path fill="#a8433f" d="M0 122c46-30 92-20 134-8s82-22 122-10v46H0z" />
      <path fill="#6f2c3f" d="M0 138c60-18 130 6 256-10v22H0z" />
    </svg>
  );
}

function NightScene() {
  return (
    <svg viewBox="0 -42 256 192" aria-hidden="true">
      <defs>
        <linearGradient id="night" x2="0" y2="1">
          <stop stopColor="#27215c" />
          <stop offset="1" stopColor="#7f8fd0" />
        </linearGradient>
      </defs>
      <path fill="url(#night)" d="M0-42h256v192H0z" />
      <circle cx="182" cy="44" r="22" fill="#f1f4ff" />
      <path fill="#cfd7f3" d="M196 27a22 22 0 1 1-31 31 24 24 0 0 0 31-31z" />
      <path fill="#fff" d="M38 24h3v3h-3zM84 44h2v2h-2zM112 18h3v3h-3zM230 22h2v2h-2zM20 62h2v2h-2zM138 56h2v2h-2z" />
      <path fill="#5363a8" d="M0 98h256v52H0z" />
      <path fill="#e3e9ff" d="M166 102h34v3h-34zM172 110h24v3h-24zM162 119h36v3h-36zM176 129h16v3h-16z" />
      <path fill="#1f1c4d" d="M22 104C34 78 42 46 56 42s18 18 28 24 16 24 26 38z" />
      <path fill="#3c3a7d" d="M22 104C34 78 42 46 56 42c-6 20 2 40-10 62z" />
      <path fill="#35468d" d="M0 132q32-12 64 0t64 0 64 0 64 0v18H0z" />
    </svg>
  );
}

function Handheld({ side, title, lost, onFaint }) {
  return (
    <section className={`handheld ${side}`} aria-label={`${title} party`}>
      <div className="lid">
        <i className="speaker" />
        <div className="screen scene">
          {side === "gold" ? <DayScene /> : <NightScene />}
          <p>{title}</p>
        </div>
        <i className="speaker" />
      </div>
      <div className="hinge" />
      <div className="base">
        <i className="pad" />
        <ul className="screen party">
          {PAIRS.map((pair, i) => {
            const [name, level, sprite] = pair[side];
            const state = !lost[i] ? "alive" : lost[i] === side ? "fainted" : "released";
            return (
              <li key={name}>
                <button
                  className={state}
                  disabled={state !== "alive"}
                  onClick={() => onFaint(i, side)}
                  aria-label={state === "alive" ? `Make ${name} faint` : `${name}, ${state}`}
                >
                  <span>{name}</span>
                  <small>{{ alive: `Lv ${level}`, fainted: "KO", released: "Gone" }[state]}</small>
                  <img src={sprite.src} width="32" height="32" alt="" />
                  <i><b /></i>
                </button>
              </li>
            );
          })}
        </ul>
        <div className="keys" aria-hidden="true">
          <i>X</i><i>Y</i><i>A</i><i>B</i>
          <b>Start</b><b>Select</b>
        </div>
      </div>
    </section>
  );
}

export default function LinkedHandhelds({ children }) {
  const [lost, setLost] = useState(START);
  const [last, setLast] = useState(1);

  const faint = (i, side) => {
    setLost({ ...lost, [i]: side });
    setLast(i);
  };
  const reset = () => {
    setLost({});
    setLast(null);
  };

  const pair = PAIRS[last];
  const from = lost[last];
  const other = from === "gold" ? "silver" : "gold";

  return (
    <div className="stage">
      <div className="pitch">{children}</div>
      <svg className="cord" viewBox="0 0 400 90" preserveAspectRatio="none" aria-hidden="true">
        <path d={CORD} />
        {pair && <path key={`${last}${from}`} className={`pulse from-${from}`} d={CORD} pathLength="100" />}
      </svg>
      <Handheld side="gold" title="HeartGold" lost={lost} onFaint={faint} />
      <Handheld side="silver" title="SoulSilver" lost={lost} onFaint={faint} />
      <div className="story">
        <p aria-live="polite">
          {pair
            ? `${pair[from][0]} fainted, so ${pair[other][0]} was released. They were linked at ${pair.met === "Starter" ? "the start" : pair.met}.`
            : "Everyone is alive. Pick a Pokémon on either screen to make it faint."}
        </p>
        {pair ? <button onClick={reset}>Start over</button> : null}
        <small>Demo with sample teams. Tap a Pokémon to make it faint.</small>
      </div>
    </div>
  );
}
