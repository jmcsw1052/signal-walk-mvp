import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const [html, robots, sitemap] = await Promise.all([
  readFile(new URL("../index.html", import.meta.url), "utf8"),
  readFile(new URL("../public/robots.txt", import.meta.url), "utf8"),
  readFile(new URL("../public/sitemap.xml", import.meta.url), "utf8"),
]);

test("homepage has Korean search metadata and an absolute canonical URL", () => {
  assert.match(html, /<html lang="ko">/);
  assert.match(html, /<title>[^<]+<\/title>/);
  assert.match(html, /name="description"/);
  assert.match(html, /name="robots" content="index, follow/);
  assert.match(html, /rel="canonical" href="https:\/\/signal-walk\.onrender\.com\/"\s*\/>/);
  assert.match(html, /application\/ld\+json/);
  assert.match(html, /<h1>Signal Walk/);
});

test("robots.txt permits crawling and references the deployed sitemap", () => {
  assert.match(robots, /User-agent: \*/);
  assert.match(robots, /Allow: \/\s/);
  assert.match(robots, /Sitemap: https:\/\/signal-walk\.onrender\.com\/sitemap\.xml/);
});

test("sitemap contains the canonical homepage", () => {
  assert.match(sitemap, /<urlset/);
  assert.match(sitemap, /<loc>https:\/\/signal-walk\.onrender\.com\/<\/loc>/);
});
