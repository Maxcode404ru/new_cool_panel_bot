import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const siteUrl = (process.env.INDEXNOW_HOST || process.env.NEXT_PUBLIC_SITE_URL || "https://vpn.twentur.com").replace(/\/+$/, "");
const origin = new URL(siteUrl).origin;
const hostname = new URL(origin).host;
const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const publicDir = path.join(rootDir, "public");

const keyName = (await readdir(publicDir)).find((name) => /^[a-f0-9]{32}\.txt$/.test(name));
if (!keyName) {
  console.error("IndexNow key file was not found in public/.");
  process.exit(1);
}
const key = (await readFile(path.join(publicDir, keyName), "utf8")).trim();
const keyLocation = `${origin}/${keyName}`;

let urlList = process.argv.slice(2);
if (urlList.length === 0) {
  const response = await fetch(`${origin}/sitemap.xml`);
  if (!response.ok) {
    console.error(`Could not read sitemap: HTTP ${response.status}`);
    process.exit(1);
  }
  const xml = await response.text();
  urlList = [...xml.matchAll(/<loc>(.*?)<\/loc>/g)].map((match) => match[1]);
}
urlList = urlList.filter((value) => {
  try {
    return new URL(value).origin === origin;
  } catch {
    return false;
  }
});
if (urlList.length === 0) {
  console.error("No same-origin URLs to submit.");
  process.exit(1);
}

const response = await fetch("https://api.indexnow.org/indexnow", {
  method: "POST",
  headers: { "Content-Type": "application/json; charset=utf-8" },
  body: JSON.stringify({ host: hostname, key, keyLocation, urlList }),
});
console.log(`IndexNow ${origin}: HTTP ${response.status}, ${urlList.length} URL(s).`);
if (!response.ok && response.status !== 202) process.exit(1);
