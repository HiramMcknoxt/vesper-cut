//  ___
// (o o)   VESPER · the evening watch
// (   )   Vesper Cut (personal) host worker, for Corey Spangler — Cabot, Arkansas
//  ^^^
//
// Vesper Cut, Corey's own: the page is a SLIP PRINTER. Corey lines up files
// from his Google Drive inbox in three lanes, drags them into order, and
// presses GO; the page prints a job slip (JSON) that he pastes to Vesper.
// Vesper's runner (run_job.py) does the cut against his Drive with her own
// connected Drive access and drops the finished cut in "Vesper Cut —
// Finished". The page NEVER holds Google credentials and stores nothing.
//
// The one live wire: GET /api/inbox fetches the inbox index — a small JSON
// file in Corey's Drive ("Vesper Cut System" folder, shared
// anyone-with-the-link) that Vesper maintains with refresh_inbox.py. It
// lists names/ids/sizes only. The whole site sits behind Cloudflare Access
// (Corey only), and this endpoint inherits that gate.
//
// AGPLv3 — see LICENSE in the vesper-cut-host folder.

const INDEX_ID = "1vnSMcJgf1mjeHV0IL9KSioK0L2qIFZur"; // vesper-cut-inbox.json in Drive

function json(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/api/inbox") {
      try {
        const r = await fetch(
          `https://drive.google.com/uc?export=download&id=${INDEX_ID}`,
          { redirect: "follow" });
        if (!r.ok) throw new Error("index fetch HTTP " + r.status);
        const idx = await r.json();
        return json(idx);
      } catch (e) {
        return json({
          error: "The inbox list didn't load (" + ((e && e.message) || e) +
                 "). Tell Vesper to refresh the inbox list.",
          files: [],
        }, 502);
      }
    }
    if (url.pathname.startsWith("/api/")) {
      return json({ error: "not found" }, 404);
    }
    return env.ASSETS.fetch(request);
  },
};
