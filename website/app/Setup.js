"use client";

import { useState } from "react";

const DOCS = "https://github.com/Ha-Lyn/pokesoulink/blob/main";
const CLONE = "git clone https://github.com/Ha-Lyn/pokesoulink.git\ncd pokesoulink\n";
const LUA_BRIDGE = (python, file) =>
  `${python} tools/soullink/bridge.py --backend mmap --file ${file} --relay <RELAY_IP>:43383 --room johto-duo --inspect`;
const LUA_NOTE =
  "Open the ROM in BizHawk or DeSmuME and load tools/soullink/emu_bridge.lua in its Lua console first.";

const SYSTEMS = {
  Linux: {
    build: `${CLONE}make COMPARE=0`,
    relay: "python3 tools/soullink/relay_server.py --port 43383",
    bridge:
      "python3 tools/soullink/bridge.py --backend procmem --process melonDS --relay <RELAY_IP>:43383 --room johto-duo --inspect",
    note: "Open the ROM in melonDS or DeSmuME first. The bridge reads the emulator's memory directly.",
  },
  macOS: {
    build: `${CLONE}./scripts/setup-macos.sh\n./scripts/build.sh COMPARE=0`,
    relay: "python3 tools/soullink/relay_server.py --port 43383",
    bridge: LUA_BRIDGE("python3", "/tmp/pokesoullink_mailbox.bin"),
    note: LUA_NOTE,
  },
  Windows: {
    build: `${CLONE}make COMPARE=0`,
    relay: "python tools/soullink/relay_server.py --port 43383",
    bridge: LUA_BRIDGE("python", "pokesoullink_mailbox.bin"),
    note: `${LUA_NOTE} Point --file at the mailbox file the script creates.`,
  },
};

function Code({ children }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(children);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard access can be denied; the text is still selectable.
    }
  };
  return (
    <div className="code">
      <pre tabIndex={0}><code>{children}</code></pre>
      <button onClick={copy}>{copied ? "Copied" : "Copy"}</button>
    </div>
  );
}

export default function Setup() {
  const [system, setSystem] = useState("Linux");
  const s = SYSTEMS[system];
  return (
    <>
      <div className="systems" role="group" aria-label="Operating system">
        {Object.keys(SYSTEMS).map((name) => (
          <button key={name} aria-pressed={name === system} onClick={() => setSystem(name)}>
            {name}
          </button>
        ))}
      </div>
      <ol className="steps">
        <li>
          <h3>Build the ROM</h3>
          <p>
            Both players do this. You supply the Metrowerks compiler and the Nitro SDK, which can't be
            redistributed. The <a href={`${DOCS}/INSTALL.md`}>install guide</a> covers the full toolchain.
          </p>
          <Code>{s.build}</Code>
        </li>
        <li>
          <h3>Start the relay</h3>
          <p>
            One machine that both players can reach. The same LAN, Tailscale and ZeroTier all work.
            For a public server, follow the{" "}
            <a href={`${DOCS}/docs/soulink/connection-and-monitoring-tutorial.md#hosting-the-relay-on-a-public-linux-server`}>
              hosting steps
            </a>{" "}
            and set a private room code.
          </p>
          <Code>{s.relay}</Code>
        </li>
        <li>
          <h3>Join the same room</h3>
          <p>{s.note} Then each player runs the bridge with the same room code.</p>
          <Code>{s.bridge}</Code>
        </li>
      </ol>
    </>
  );
}
