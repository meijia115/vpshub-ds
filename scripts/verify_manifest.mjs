#!/usr/bin/env node
// Verify deps-manifest.json against deps-manifest.sig using the registry public key.
// usage: verify_manifest.mjs <manifest.json> <manifest.sig> [public-key.pem]
import { createPublicKey, verify } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const [, , manifestPath, sigPath, keyArg] = process.argv;
if (!manifestPath || !sigPath) {
  console.error("usage: verify_manifest.mjs <manifest.json> <manifest.sig> [public-key.pem]");
  process.exit(2);
}
const pubPath = keyArg || path.join(here, "..", "keys", "registry_ed25519_public.pem");
const pub = createPublicKey(fs.readFileSync(pubPath, "utf8"));
if (pub.asymmetricKeyType !== "ed25519") throw new Error("public key is not Ed25519");
const sig = Buffer.from(fs.readFileSync(sigPath, "utf8"), "base64");
if (sig.length !== 64) throw new Error(`bad Ed25519 signature length: ${sig.length}`);
const ok = verify(null, fs.readFileSync(manifestPath), pub, sig);
if (!ok) {
  console.error("[verify] SIGNATURE INVALID");
  process.exit(1);
}
console.log("[verify] Ed25519 signature OK");
