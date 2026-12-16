#!/usr/bin/env node
// Sign the exact bytes of deps-manifest.json with an Ed25519 private key.
// The key is provided through the REGISTRY_SIGNING_KEY environment variable
// (base64 of a PKCS#8 PEM, or the PEM itself with literal \n escapes accepted).
import { createPrivateKey, sign } from "node:crypto";
import fs from "node:fs";

const [, , manifestPath, sigPath] = process.argv;
if (!manifestPath || !sigPath) {
  console.error("usage: sign_manifest.mjs <manifest.json> <out.sig>");
  process.exit(2);
}

function loadPrivateKey(raw) {
  let pem = raw.trim();
  // GitHub Secret entered as one line: base64(PEM)
  if (!pem.includes("BEGIN ")) {
    try {
      pem = Buffer.from(pem, "base64").toString("utf8").trim();
    } catch {
      // fall through to the helpful error below
    }
  }
  pem = pem.replace(/\\n/g, "\n");
  if (!pem.includes("BEGIN PRIVATE KEY")) {
    throw new Error("REGISTRY_SIGNING_KEY is not a PKCS#8 PEM or base64(PEM) Ed25519 key");
  }
  return createPrivateKey(pem);
}

const raw = process.env.REGISTRY_SIGNING_KEY || "";
if (!raw.trim()) {
  console.error("REGISTRY_SIGNING_KEY secret is not configured");
  process.exit(1);
}

const key = loadPrivateKey(raw);
if (key.asymmetricKeyType !== "ed25519") {
  console.error("REGISTRY_SIGNING_KEY is not an Ed25519 key");
  process.exit(1);
}
const data = fs.readFileSync(manifestPath);
const signature = sign(null, data, key); // Ed25519: algorithm must be null
if (signature.length !== 64) throw new Error("unexpected Ed25519 signature length");
fs.writeFileSync(sigPath, signature.toString("base64") + "\n");
console.log(`[sign] signed ${data.length} manifest bytes, base64 signature ${signature.length} bytes -> ${sigPath}`);
