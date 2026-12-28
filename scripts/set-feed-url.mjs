import { readFile, writeFile } from "node:fs/promises";

const repository = process.env.GITHUB_REPOSITORY;
const branch = process.env.GITHUB_REF_NAME;

if (!repository || !branch) {
  throw new Error("GITHUB_REPOSITORY and GITHUB_REF_NAME are required.");
}

const path = new URL("../www/index.html", import.meta.url);
const html = await readFile(path, "utf8");
const feedUrl = `https://raw.githubusercontent.com/${repository}/${encodeURIComponent(branch)}/docs/signals.json`;

if (!html.includes("__DEFAULT_SIGNALS_URL__")) {
  throw new Error("Could not find the default feed URL placeholder in www/index.html.");
}

await writeFile(path, html.replace("__DEFAULT_SIGNALS_URL__", feedUrl));
