import { dirname } from "node:path";
import { fileURLToPath } from "node:url";

export default {
  output: "export",
  turbopack: { root: dirname(fileURLToPath(import.meta.url)) },
};
