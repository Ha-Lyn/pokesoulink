import { Gabarito, Pixelify_Sans } from "next/font/google";
import "./globals.css";

const sans = Gabarito({ subsets: ["latin", "latin-ext"], variable: "--sans" });
const pixel = Pixelify_Sans({ subsets: ["latin", "latin-ext"], variable: "--pixel" });

const title = "PokéSoulLink: Soul Link Nuzlocke for HeartGold and SoulSilver";
const description =
  "A free, open-source mod that links two Pokémon HeartGold and SoulSilver runs over the network. Catches pair up, and when one Pokémon faints, its partner is released.";

export const metadata = {
  title,
  description,
  openGraph: { title, description, type: "website" },
  // The page has a fixed palette; Dark Reader would recolor the art and break hydration.
  other: { "darkreader-lock": "true" },
};

// Runs before first paint so a saved or system dark theme never flashes light.
const themeScript = `{let t;try{t=localStorage.getItem("theme")}catch{}
if(t!=="dark"&&t!=="light")t=matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";
document.documentElement.dataset.theme=t}`;

export default function RootLayout({ children }) {
  return (
    <html lang="en" className={`${sans.variable} ${pixel.variable}`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
