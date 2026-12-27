// Test the exact pinned SDK's real manifest validator and config persistence syntax.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { test } from "node:test";

const sdk = process.argv[2] ?? process.env.TG_SDK;
assert(sdk, "Provide the pinned platform checkout");
const { validateManifest, configText, parseConfig } = await import(
  pathToFileURL(resolve(sdk, "host/core/src/mod/manifest.ts"))
);
const mod = validateManifest(JSON.parse(readFileSync(new URL("../mod.json", import.meta.url))));

test("new install has unchanged credential and security defaults, without consent", () => {
  assert.deepEqual(parseConfig(mod, configText(mod, {})), {
    username: "tinkerglass", password: "tinkerglass", security: "ftp",
    allow_default_password: false,
  });
  assert.match(configText(mod, {}), /^allow_default_password=0$/m);
  assert.equal(mod.config.password.secret, true);
  assert.equal(mod.config.allow_default_password.live ?? false, false);
});
test("existing custom credentials and FTPS survive upgrade without consent", () => {
  const values = parseConfig(mod, "username=pilot\npassword=my.p4ss!\nsecurity=ftps\n");
  assert.deepEqual(values, { username: "pilot", password: "my.p4ss!", security: "ftps", allow_default_password: false });
});
test("explicit consent is persisted as canonical 1; false/malformed is not consent", () => {
  const enabled = configText(mod, { allow_default_password: true });
  assert.match(enabled, /^allow_default_password=1$/m);
  assert.equal(parseConfig(mod, enabled).allow_default_password, true);
  for (const raw of ["", "0", "true", "1x", "2"]) {
    assert.equal(parseConfig(mod, "allow_default_password=" + raw + "\n").allow_default_password, false);
  }
});
