import { useEffect, useMemo, useState } from "react";
import { api } from "../api";

/** The offline manual, served by the app itself from docs/manual/*.md.
 *
 * The whole manual arrives in one response, which is what lets the search work with no round trip and with
 * no network at all. The renderer below is deliberately small: the manual uses headings, tables, lists,
 * fenced code, links, bold and rules, and nothing else, so a full Markdown dependency would be ~40 kB to
 * support syntax the manual never uses.
 */
type Page = { name: string; title: string; text: string };
type Manual = { pages: Page[]; count: number; path: string; note: string };

const esc = (s: string) =>
  s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/** Inline: `code`, **bold**, *italic*, [text](page.md). Escaped first, so the manual cannot inject HTML. */
function inline(s: string): string {
  let out = esc(s);
  out = out.replace(/`([^`]+)`/g, '<code>$1</code>');
  out = out.replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
  out = out.replace(/(^|[^*])\*([^*]+)\*/g, "$1<i>$2</i>");
  // internal links become buttons the view handles; anything else is left as plain text, since the manual
  // is offline and an external link would be a dead end.
  out = out.replace(/\[([^\]]+)\]\(([a-z0-9-]+\.md)\)/g,
    (_m, text, href) => `<a href="#" data-page="${href}">${text}</a>`);
  out = out.replace(/\[([^\]]+)\]\((https?:[^)]+)\)/g, "$1");
  return out;
}

function render(md: string): string {
  const lines = md.split("\n");
  const html: string[] = [];
  let i = 0;
  let list: "ul" | "ol" | null = null;
  const closeList = () => { if (list) { html.push(`</${list}>`); list = null; } };

  while (i < lines.length) {
    const ln = lines[i];

    if (ln.startsWith("```")) {                               // fenced code
      closeList();
      const body: string[] = [];
      i++;
      while (i < lines.length && !lines[i].startsWith("```")) body.push(lines[i++]);
      i++;
      html.push(`<pre><code>${esc(body.join("\n"))}</code></pre>`);
      continue;
    }

    if (/^\|/.test(ln) && /^\|[\s:|-]+\|?\s*$/.test(lines[i + 1] ?? "")) {   // table
      closeList();
      const cells = (r: string) => r.replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const head = cells(ln);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && /^\|/.test(lines[i])) rows.push(cells(lines[i++]));
      html.push('<table class="t"><thead><tr>' +
        head.map((h) => `<th>${inline(h)}</th>`).join("") + "</tr></thead><tbody>" +
        rows.map((r) => "<tr>" + r.map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>").join("") +
        "</tbody></table>");
      continue;
    }

    const h = /^(#{1,4})\s+(.*)$/.exec(ln);
    if (h) {
      closeList();
      const lvl = h[1].length;
      html.push(`<h${lvl} id="${h[2].toLowerCase().replace(/[^a-z0-9]+/g, "-")}">${inline(h[2])}</h${lvl}>`);
      i++;
      continue;
    }

    if (/^(-{3,}|\*{3,})\s*$/.test(ln)) { closeList(); html.push("<hr />"); i++; continue; }

    const li = /^(\s*)([-*]|\d+\.)\s+(.*)$/.exec(ln);
    if (li) {
      const want = /^\d/.test(li[2]) ? "ol" : "ul";
      if (list !== want) { closeList(); html.push(`<${want}>`); list = want; }
      html.push(`<li>${inline(li[3])}</li>`);
      i++;
      continue;
    }

    if (!ln.trim()) { closeList(); i++; continue; }

    closeList();
    const para: string[] = [];
    while (i < lines.length && lines[i].trim() && !/^[#>|`-]/.test(lines[i])) para.push(lines[i++]);
    if (para.length) html.push(`<p>${inline(para.join(" "))}</p>`);
    else { html.push(`<p>${inline(lines[i])}</p>`); i++; }
  }
  closeList();
  return html.join("\n");
}

export default function Manual() {
  const [m, setM] = useState<Manual | null>(null);
  const [page, setPage] = useState("index.md");
  const [q, setQ] = useState("");
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api<Manual>("/api/manual").then(setM).catch((e) => setErr((e as Error).message));
  }, []);

  const hits = useMemo(() => {
    if (!m || q.trim().length < 2) return null;
    const needle = q.toLowerCase();
    return m.pages
      .map((p) => {
        const text = p.text.toLowerCase();
        let n = 0, from = 0, at = text.indexOf(needle, 0);
        const lines: string[] = [];
        while (at >= 0) {
          n++;
          if (lines.length < 3) {
            const s = p.text.lastIndexOf("\n", at) + 1;
            const e = p.text.indexOf("\n", at);
            lines.push(p.text.slice(s, e < 0 ? undefined : e).trim());
          }
          from = at + needle.length;
          at = text.indexOf(needle, from);
        }
        return { page: p, n, lines };
      })
      .filter((h) => h.n > 0)
      .sort((a, b) => b.n - a.n);
  }, [m, q]);

  const current = m?.pages.find((p) => p.name === page) ?? m?.pages[0];
  const body = useMemo(() => (current ? render(current.text) : ""), [current]);

  if (err) return <div className="card">The manual could not be loaded: {err}</div>;
  if (!m) return <div className="card faint">Loading the manual…</div>;

  return (
    <>
      <Header title="User manual" sub="Everything about the system, offline. Nothing on these pages needs the internet." />
      <div className="grid" style={{ gridTemplateColumns: "240px 1fr", gap: 14, alignItems: "start" }}>
        <div className="card" style={{ position: "sticky", top: 0 }}>
          <input placeholder="Search the manual…" value={q} onChange={(e) => setQ(e.target.value)}
                 style={{ width: "100%", boxSizing: "border-box", marginBottom: 10 }} />
          {hits ? (
            <div style={{ fontSize: 12 }}>
              <div className="faint" style={{ marginBottom: 6 }}>
                {hits.length ? `${hits.length} page${hits.length > 1 ? "s" : ""}` : "nothing found"}
              </div>
              {hits.map((h) => (
                <button key={h.page.name} className={`btn sm ${page === h.page.name ? "primary" : ""}`}
                        style={{ width: "100%", textAlign: "left", marginBottom: 4 }}
                        onClick={() => setPage(h.page.name)}>
                  {h.page.title} <span className="faint">({h.n})</span>
                </button>))}
            </div>
          ) : (
            <div style={{ display: "grid", gap: 2 }}>
              {m.pages.map((p) => (
                <button key={p.name} className={`btn sm ${page === p.name ? "primary" : ""}`}
                        style={{ width: "100%", textAlign: "left" }}
                        onClick={() => setPage(p.name)}>{p.title}</button>))}
            </div>
          )}
          <div className="faint" style={{ fontSize: 11, marginTop: 10 }}>
            {m.count} pages · also readable as Markdown in <span className="mono">docs/manual/</span>
          </div>
        </div>

        <div className="card manual" onClick={(e) => {
          const el = (e.target as HTMLElement).closest("a[data-page]");
          if (el) { e.preventDefault(); setPage(el.getAttribute("data-page")!); }
        }}>
          {hits && hits.length > 0 && (
            <div className="note" style={{ marginBottom: 12, fontSize: 12 }}>
              Matches for <b>{q}</b> on this page:
              <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                {(hits.find((h) => h.page.name === page)?.lines ?? []).map((l, k) => <li key={k}>{l}</li>)}
              </ul>
            </div>)}
          <div dangerouslySetInnerHTML={{ __html: body }} />
        </div>
      </div>
    </>
  );
}

function Header({ title, sub }: { title: string; sub: string }) {
  return (
    <div style={{ marginBottom: 14 }}>
      <h2 style={{ margin: 0 }}>{title}</h2>
      <div className="faint" style={{ fontSize: 12.5 }}>{sub}</div>
    </div>
  );
}
