import { createReadStream } from "node:fs";
import { stat } from "node:fs/promises";
import { createServer } from "node:http";
import { resolve, sep } from "node:path";

const outputRoot = resolve(new URL("../out", import.meta.url).pathname);
const runtimeConfig = JSON.stringify({
  clientId: "12345678901234567890123456",
  region: "us-east-1",
  userPoolId: "us-east-1_Example",
});

createServer(async (request, response) => {
  const requestPath = new URL(request.url ?? "/", "http://localhost").pathname;
  if (requestPath === "/runtime-config.json") {
    response.writeHead(200, { "Content-Type": "application/json", "Cache-Control": "no-store" });
    response.end(runtimeConfig);
    return;
  }
  const relativePath = requestPath === "/" ? "index.html" : requestPath.slice(1);
  const candidate = resolve(outputRoot, relativePath);
  if (candidate !== outputRoot && !candidate.startsWith(`${outputRoot}${sep}`)) {
    response.writeHead(400).end();
    return;
  }
  try {
    const information = await stat(candidate);
    if (!information.isFile()) {
      response.writeHead(404).end();
      return;
    }
    response.writeHead(200);
    createReadStream(candidate).pipe(response);
  } catch {
    response.writeHead(404).end();
  }
}).listen(4173, "127.0.0.1");
