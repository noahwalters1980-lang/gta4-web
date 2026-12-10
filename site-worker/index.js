// GTA IV on the Web: the static page, the download, and the build's version.
//
//   GET  /start         302 to the installer for this computer
//   GET  /start/win     the Windows one (a .bat that does the whole install)
//   GET  /start/mac     the macOS one (a .command that does the same)
//   GET  /download      302 to the newest zip: ours first, then GitHub
//   GET  /files/<name>  the zip itself, served from R2
//   GET  /api/latest    { version, name, size, url } for the page to show
//   POST /_put/<token>  puts a new build in R2 (one-shot, token in the path)
//
// Our own build wins, so a release we publish here needs no other change. When
// R2 is empty the newest GitHub release is used, resolved from GitHub's own
// redirect (no API token, no rate limit).

const INSTALLERS = {
  "/start/win": { asset: "/install/win.bat", name: "GTA IV on the Web.bat" },
  "/start/mac": { asset: "/install/mac.command", name: "GTA IV on the Web.command" },
};
const POINTER = "latest.json";
// The upload token is a Worker secret (env.UPLOAD_TOKEN), not in this file: the
// source is public, and anyone with the token could replace the download.
// Without it, uploads are off; the download keeps working.
const REPOS = ["noahwalters1980-lang/gta4-web", "itzzace/gta4-web"];
const FALLBACK = {
  version: "v0.1.8",
  name: "gta4-web-v0.1.8.zip",
  size: 37122246,
  url: "https://github.com/itzzace/gta4-web/releases/download/v0.1.8/gta4-web-v0.1.8.zip",
  repo: "itzzace/gta4-web",
};

function json(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
    },
  });
}

async function hostedBuild(env) {
  if (!env.FILES) return null;
  const pointer = await env.FILES.get(POINTER);
  if (!pointer) return null;
  try {
    const meta = await pointer.json();
    if (!meta || !meta.name) return null;
    return {
      version: meta.version || "hosted",
      name: meta.name,
      size: meta.size || 0,
      url: "/files/" + meta.name,
      repo: "site",
    };
  } catch (error) {
    return null;
  }
}

async function newestRelease() {
  for (const repo of REPOS) {
    try {
      const latest = await fetch(`https://github.com/${repo}/releases/latest`, {
        redirect: "manual",
        headers: { "User-Agent": "gta4-web-site" },
      });
      const location = latest.headers.get("location") || "";
      const match = location.match(/\/releases\/tag\/([^/?#]+)$/);
      if (!match) continue;
      const version = decodeURIComponent(match[1]);
      const name = `gta4-web-${version}.zip`;
      const url = `https://github.com/${repo}/releases/download/${version}/${name}`;
      const check = await fetch(url, {
        method: "HEAD",
        redirect: "follow",
        headers: { "User-Agent": "gta4-web-site" },
      });
      if (!check.ok) continue;
      return {
        version,
        name,
        size: Number(check.headers.get("content-length")) || 0,
        url,
        repo,
      };
    } catch (error) {
      continue;
    }
  }
  return FALLBACK;
}

function isNewer(a, b) {
  const parts = (value) =>
    String(value || "")
      .replace(/^v/i, "")
      .split(/[.\-+]/)
      .map((piece) => parseInt(piece, 10) || 0);
  const left = parts(a);
  const right = parts(b);
  for (let i = 0; i < Math.max(left.length, right.length); i += 1) {
    const diff = (left[i] || 0) - (right[i] || 0);
    if (diff !== 0) return diff > 0;
  }
  return false;
}

async function newest(env) {
  const hosted = await hostedBuild(env);
  const release = await newestRelease();
  if (!hosted) return release;
  // A release published in the project's own repository wins once it is newer
  // than the build uploaded here.
  if (release.repo !== REPOS[1] && isNewer(release.version, hosted.version)) {
    return release;
  }
  return hosted;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.pathname.startsWith("/_put/") && request.method === "POST") {
      const token = env.UPLOAD_TOKEN || "";
      if (!token) return json({ error: "uploads are off" }, 503);
      if (url.pathname.slice("/_put/".length) !== token) {
        return json({ error: "no" }, 403);
      }
      if (!env.FILES) return json({ error: "no storage" }, 500);
      const name = url.searchParams.get("name") || "";
      const version = url.searchParams.get("version") || "";
      if (!/^gta4-web-v[0-9A-Za-z.\-_]+\.zip$/.test(name) || !version) {
        return json({ error: "bad name or version" }, 400);
      }
      const object = await env.FILES.put(name, request.body, {
        httpMetadata: { contentType: "application/zip" },
        customMetadata: { version },
      });
      await env.FILES.put(
        POINTER,
        JSON.stringify({ name, version, size: object.size }),
      );
      return json({ ok: true, name, version, size: object.size });
    }

    if (url.pathname.startsWith("/files/")) {
      if (!env.FILES) return new Response("not found", { status: 404 });
      const key = decodeURIComponent(url.pathname.slice("/files/".length));
      const object = await env.FILES.get(key);
      if (!object) return new Response("not found", { status: 404 });
      return new Response(object.body, {
        headers: {
          "content-type": "application/zip",
          "content-length": String(object.size),
          "content-disposition": `attachment; filename="${key}"`,
          "cache-control": "public, max-age=600",
          etag: object.httpEtag,
        },
      });
    }

    if (url.pathname === "/start") {
      // (the small installer that unpacks, places the game files and starts it)
      const platform = (request.headers.get("sec-ch-ua-platform") || "").toLowerCase();
      const agent = request.headers.get("user-agent") || "";
      const mac = platform.includes("mac") || (!platform && /Macintosh|Mac OS X/i.test(agent));
      const linux = platform.includes("linux") || (!platform && /Linux/i.test(agent) && !/Android/i.test(agent));
      // (Linux and the Steam Deck have no installer yet: the zip has the launcher)
      if (linux) return Response.redirect(new URL("/download", url).toString(), 302);
      return Response.redirect(new URL(mac ? "/start/mac" : "/start/win", url).toString(), 302);
    }

    const installer = INSTALLERS[url.pathname];
    if (installer) {
      if (request.method !== "GET" && request.method !== "HEAD") {
        return new Response("no", { status: 405 });
      }
      const asset = await env.ASSETS.fetch(new URL(installer.asset, url));
      if (!asset.ok) return new Response("installer missing", { status: 500 });
      const body = (await asset.text()).replaceAll("{{BASE}}", url.origin);
      return new Response(request.method === "HEAD" ? null : body, {
        headers: {
          "content-type": "application/octet-stream",
          "content-disposition": `attachment; filename="${installer.name}"`,
          "content-length": String(new TextEncoder().encode(body).length),
          "cache-control": "no-store",
        },
      });
    }

    if (url.pathname === "/install/bridge.py") {
      // (the small helper that makes the page's Play button start the game)
      const asset = await env.ASSETS.fetch(new URL("/install/bridge.py", url));
      if (!asset.ok) return new Response("helper missing", { status: 500 });
      const body = (await asset.text()).replaceAll("{{BASE}}", url.origin);
      return new Response(request.method === "HEAD" ? null : body, {
        headers: {
          "content-type": "text/plain; charset=utf-8",
          "content-length": String(new TextEncoder().encode(body).length),
          "cache-control": "no-store",
          "x-content-type-options": "nosniff",
        },
      });
    }

    if (url.pathname === "/check") {
      // (the page's "check this computer" link)
      return env.ASSETS.fetch(new URL("/check.html", url));
    }

    if (url.pathname === "/api/latest") {
      return new Response(JSON.stringify(await newest(env)), {
        headers: {
          "content-type": "application/json; charset=utf-8",
          "cache-control": "public, max-age=60",
        },
      });
    }

    if (url.pathname === "/download") {
      const found = await newest(env);
      return Response.redirect(new URL(found.url, url).toString(), 302);
    }

    return env.ASSETS.fetch(request);
  },
};
