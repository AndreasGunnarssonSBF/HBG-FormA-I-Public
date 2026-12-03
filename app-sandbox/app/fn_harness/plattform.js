// Serverfunktioner (app-sandbox/app/serverfn.py): plattform-objektet och själva körningen.
//
// Funktionen når bara fn-gateway. Varje anrop bär körningens nyckel, och app-sandbox gör om
// den till appen och användaren som startade körningen. Vägarna är appens egna (./data,
// ./ai, ./extern, ./paminnelser, ./me) med samma behörighet, klassning och maskning.
//
// Svaret skrivs som EN rad på stdout efter ett märke; app-sandbox läser bara den raden.

const MARKE = "\x1eFORMA_FN_SVAR ";
const kodare = new TextEncoder();
let klar = false;

function skriv(status, typ, kropp) {
  if (klar) return;
  klar = true;
  const bytes = kodare.encode("\n" + MARKE + JSON.stringify({ status, typ, kropp }) + "\n");
  let i = 0;
  while (i < bytes.length) i += Deno.stdout.writeSync(bytes.subarray(i));
}

/** Ett svar med egen statuskod: `return plattform.svar(409, { fel: "Fullbokat" })`. */
class Svar {
  constructor(status, body) {
    this.status = Number(status) || 200;
    this.body = body;
  }
}

/** Fel från plattformens vägar. `status` är vägens statuskod (t.ex. 403 eller 429). */
export class PlattformsFel extends Error {
  constructor(status, detail, data) {
    super(detail);
    this.name = "PlattformsFel";
    this.status = status;
    this.data = data;
  }
}

function skapaPlattform(u) {
  const bas = String(u.gateway).replace(/\/+$/, "") + "/_fn";

  async function anropa(api, vag = "", { method = "GET", body, query } = {}) {
    const ren = String(vag ?? "").replace(/^\/+/, "");
    const url = new URL(bas + "/" + api + (ren ? "/" + ren : ""));
    if (query && typeof query === "object") {
      for (const [k, v] of Object.entries(query)) {
        if (v !== undefined && v !== null) url.searchParams.set(k, String(v));
      }
    }
    const headers = { authorization: "Bearer " + u.nyckel };
    let kropp;
    if (body !== undefined) {
      headers["content-type"] = "application/json";
      kropp = JSON.stringify(body);
    }
    const r = await fetch(url, { method, headers, body: kropp });
    const text = await r.text();
    let data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = text;
      }
    }
    if (!r.ok) {
      let detail = data && typeof data === "object" ? (data.detail ?? data.error?.message) : null;
      if (typeof detail !== "string") detail = `Plattformen svarade ${r.status}.`;
      throw new PlattformsFel(r.status, detail, data);
    }
    return data;
  }

  const e = encodeURIComponent;
  return Object.freeze({
    data: Object.freeze({
      list: (samling, query) => anropa("data", e(samling), { query }),
      get: (samling, id) => anropa("data", `${e(samling)}/${e(id)}`),
      create: (samling, data) => anropa("data", e(samling), { method: "POST", body: data }),
      update: (samling, id, data) => anropa("data", `${e(samling)}/${e(id)}`, { method: "PUT", body: data }),
      remove: (samling, id) => anropa("data", `${e(samling)}/${e(id)}`, { method: "DELETE" }),
      summarize: (samling, query) => anropa("data", `${e(samling)}/_sammanstall`, { query }),
      batch: (operationer) => anropa("data", "_batch", { method: "POST", body: { operationer } }),
    }),
    ai: Object.freeze({
      chat: (body) => anropa("ai", "chat", { method: "POST", body }),
      text: async (fraga, opts = {}) => {
        const d = await anropa("ai", "chat", {
          method: "POST",
          body: { ...opts, messages: [{ role: "user", content: String(fraga) }] },
        });
        return d?.choices?.[0]?.message?.content ?? "";
      },
      embed: (input) => anropa("ai", "embed", { method: "POST", body: { input } }),
    }),
    extern: (vag, query) => anropa("extern", vag, { query }),
    paminnelser: Object.freeze({
      add: (paminnelse) => anropa("paminnelser", "", { method: "POST", body: paminnelse }),
      list: () => anropa("paminnelser"),
      remove: (id) => anropa("paminnelser", e(id), { method: "DELETE" }),
    }),
    me: () => anropa("me"),
    svar: (status, body) => new Svar(status, body),
  });
}

function skrivVarde(status, varde) {
  if (typeof varde === "string") skriv(status, "text", varde);
  else skriv(status, "json", JSON.stringify(varde ?? null));
}

export async function kor(fn, u) {
  const vakt = setTimeout(() => {
    skriv(504, "json", JSON.stringify({ detail: `Serverfunktionen ${u.funktion} tog för lång tid och avbröts.` }));
    Deno.exit(0);
  }, u.tidsgrans_ms);
  try {
    if (typeof fn !== "function") {
      skriv(500, "json", JSON.stringify({
        detail: `server/${u.funktion}.js saknar \`export default async (req, plattform) => …\`.`,
      }));
      return;
    }
    const req = Object.freeze({ ...u.req });
    const res = await fn(req, skapaPlattform(u));
    if (res instanceof Svar) {
      skrivVarde(res.status, res.body);
    } else if (res instanceof Response) {
      const t = await res.text();
      const ct = res.headers.get("content-type") || "";
      skriv(res.status, ct.includes("json") ? "json" : "text", t);
    } else {
      skrivVarde(200, res);
    }
  } catch (err) {
    if (err instanceof PlattformsFel && err.status >= 400 && err.status < 500) {
      skriv(err.status, "json", JSON.stringify({ detail: err.message }));
    } else {
      const text = String(err?.message ?? err).slice(0, 300);
      skriv(500, "json", JSON.stringify({ detail: `Serverfunktionen ${u.funktion} kastade ett fel: ${text}` }));
    }
  } finally {
    clearTimeout(vakt);
    Deno.exit(0);
  }
}
