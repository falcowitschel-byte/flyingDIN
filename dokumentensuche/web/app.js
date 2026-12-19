// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
// Oberfläche der Dokumentensuche. Dokumenttexte werden nur als Text eingefügt (textContent), nie als HTML.

const $ = (id) => document.getElementById(id);
const eingabe = $("eingabe");
const liste = $("vorschlaege");
let zeitgeber = 0;
let anfrageNr = 0;

// Zugriffstoken (nur bei Serverbetrieb): einmal als Adresse …/#token=… öffnen, danach aus der Sitzung
function tokenLesen() {
  const treffer = /(?:^#|&)token=([^&]+)/.exec(location.hash);
  if (treffer) {
    sessionStorage.setItem("token", decodeURIComponent(treffer[1]));
    history.replaceState(null, "", location.pathname + location.search);
  }
  return sessionStorage.getItem("token") || "";
}
const token = tokenLesen();

function kopf(weitere) {
  return token ? { ...weitere, Authorization: "Bearer " + token } : weitere;
}

function element(tag, klasse, text) {
  const e = document.createElement(tag);
  if (klasse) e.className = klasse;
  if (text !== undefined && text !== null) e.textContent = String(text);
  return e;
}

async function holen(pfad, werte) {
  const url = new URL(pfad, window.location.origin);
  Object.entries(werte || {}).forEach(([k, v]) => { if (v) url.searchParams.set(k, v); });
  const antwort = await fetch(url, { headers: kopf({ Accept: "application/json" }) });
  const daten = await antwort.json();
  if (!antwort.ok) throw new Error(daten.fehler || "Fehler");
  return daten;
}

async function senden(pfad, daten) {
  const antwort = await fetch(pfad, {
    method: "POST", headers: kopf({ "Content-Type": "application/json" }), body: JSON.stringify(daten),
  });
  return antwort.json();
}

function rahmen(daten) {
  $("modus").textContent = `Modus ${daten.modus}: ${daten.hinweis}`;
  $("stand").textContent = daten.stand?.hinweis || "";
}

// Auszug mit <em>-Markierungen sicher aufbauen: alles andere bleibt reiner Text.
function auszug(text) {
  const p = element("p", "auszug");
  String(text || "").split(/(<em>[^<]*<\/em>)/).forEach((stueck) => {
    const treffer = /^<em>([^<]*)<\/em>$/.exec(stueck);
    p.appendChild(treffer ? element("em", "", treffer[1]) : document.createTextNode(stueck));
  });
  return p;
}

// Vorschläge als Knöpfe: Pfeil runter springt aus dem Eingabefeld in die Liste, Esc zurück.
function vorschlaegeZeigen(eintraege) {
  liste.replaceChildren();
  eintraege.forEach((v) => {
    const knopf = element("button");
    knopf.type = "button";
    knopf.appendChild(element("span", "nummer", v.nummer));
    knopf.appendChild(document.createTextNode(v.klartext));
    knopf.addEventListener("click", () => uebernehmen(v));
    const li = element("li");
    li.appendChild(knopf);
    liste.appendChild(li);
  });
  liste.hidden = eintraege.length === 0;
}

function uebernehmen(v) {
  eingabe.value = v.nummer;
  vorschlaegeZeigen([]);
  eingabe.focus();
  suchen();
}

function weiter(schritt) {
  const knoepfe = [...liste.querySelectorAll("button")];
  if (!knoepfe.length) return;
  const ziel = knoepfe.indexOf(document.activeElement) + schritt;
  if (ziel < 0) eingabe.focus();
  else knoepfe[Math.min(ziel, knoepfe.length - 1)].focus();
}

async function vervollstaendigen() {
  const text = eingabe.value.trim();
  if (!text) { vorschlaegeZeigen([]); return; }
  const nr = ++anfrageNr;
  try {
    const daten = await holen("/api/vervollstaendigen", { q: text });
    if (nr === anfrageNr) vorschlaegeZeigen(daten.vorschlaege);
  } catch {
    vorschlaegeZeigen([]); // Vorschläge sind entbehrlich: bei Fehlern einfach keine zeigen
  }
}

async function oeffnen(quelle, was) {
  const antwort = await senden("/api/oeffnen", { quelle, was });
  if (antwort.fehler) $("stand").textContent = antwort.fehler;
}

function vorausschau(t) {
  const ul = element("ul", "voraus");
  (t.vorausschau || []).forEach((v) => {
    const teile = [v.was, v.bezeichnung, v.ausgabe, v.seite ? `S. ${v.seite}` : ""].filter(Boolean);
    ul.appendChild(element("li", "", teile.join(" · ")));
  });
  return ul;
}

function trefferZeigen(daten) {
  const ol = $("treffer");
  ol.replaceChildren();
  if (daten.schwach) ol.appendChild(element("li", "meta", daten.schwach));
  if (!daten.treffer.length) ol.appendChild(element("li", "meta", "Keine passende Stelle gefunden."));
  daten.treffer.forEach((t) => {
    const li = element("li");
    li.appendChild(element("h3", "", t.bezeichnung || t.titel));
    const meta = [t.dokumentart, t.ausgabe, t.stand, t.sammlung, t.seiten?.length ? `Seite ${t.seiten.join(", ")}` : ""];
    li.appendChild(element("p", "meta", meta.filter(Boolean).join(" · ")));
    li.appendChild(element("p", "pfad", t.pfad));
    li.appendChild(auszug(t.auszug));
    if (t.gefunden_ueber?.length) li.appendChild(element("p", "meta", `Gefunden über: ${t.gefunden_ueber.join("; ")}`));
    if (t.vorausschau) li.appendChild(vorausschau(t));
    if (t.hinweise?.length) li.appendChild(element("p", "meta", t.hinweise.join(" · ")));
    const reihe = element("div", "knopfreihe");
    const ordner = element("button", "", "Ordner öffnen");
    ordner.type = "button";
    ordner.addEventListener("click", () => oeffnen(t.quelle, "ordner"));
    const datei = element("button", "", "Datei öffnen");
    datei.type = "button";
    datei.addEventListener("click", () => oeffnen(t.quelle, "datei"));
    reihe.append(ordner, datei);
    li.appendChild(reihe);
    ol.appendChild(li);
  });
}

function alternativenZeigen(vorschlaege) {
  const bereich = $("alternativen");
  bereich.replaceChildren();
  (vorschlaege || []).forEach((v, i) => {
    if (i === 0) bereich.appendChild(element("span", "", "Versuchen Sie auch:"));
    const knopf = element("button", "", v);
    knopf.type = "button";
    knopf.addEventListener("click", () => { eingabe.value = v; suchen(); });
    bereich.appendChild(knopf);
  });
  bereich.hidden = !vorschlaege?.length;
}

async function suchen() {
  const text = eingabe.value.trim();
  if (!text) return;
  vorschlaegeZeigen([]);
  try {
    const daten = await holen("/api/suchen", { q: text, sammlung: $("sammlung").value, vorschlag: "1" });
    rahmen(daten);
    trefferZeigen(daten);
    alternativenZeigen(daten.vorschlaege);
  } catch (error_) {
    $("stand").textContent = error_.message;
  }
}

async function synonymeLaden() {
  const daten = await holen("/api/synonyme");
  const ul = $("synonymliste");
  ul.replaceChildren();
  daten.vorschlaege.filter((g) => g.status === "vorgeschlagen").forEach((g) => {
    const li = element("li", "", `${g.begriffe.join(" ; ")} `);
    ["bestaetigt", "abgelehnt"].forEach((entscheidung) => {
      const knopf = element("button", "", entscheidung === "bestaetigt" ? "Annehmen" : "Ablehnen");
      knopf.type = "button";
      knopf.addEventListener("click", async () => { await senden("/api/synonyme", { nr: g.nr, entscheidung }); synonymeLaden(); });
      li.appendChild(knopf);
    });
    ul.appendChild(li);
  });
  $("synonyme").hidden = ul.children.length === 0;
}

async function start() {
  try {
    const daten = await holen("/api/status");
    rahmen(daten);
    daten.sammlungen.forEach((s) => {
      const option = element("option", "", s.name);
      option.value = s.name;
      $("sammlung").appendChild(option);
    });
    synonymeLaden();
  } catch (error_) {
    $("stand").textContent = error_.message;
  }
}

eingabe.addEventListener("input", () => {
  clearTimeout(zeitgeber);
  zeitgeber = setTimeout(vervollstaendigen, 60);
});
function tasten(ereignis) {
  if (ereignis.key === "ArrowDown" || ereignis.key === "ArrowUp") {
    ereignis.preventDefault();
    weiter(ereignis.key === "ArrowDown" ? 1 : -1);
  } else if (ereignis.key === "Escape") {
    vorschlaegeZeigen([]);
    eingabe.focus();
  }
}
eingabe.addEventListener("keydown", tasten);
liste.addEventListener("keydown", tasten);
// Liste schließen, sobald der Fokus das Feld samt Vorschlägen verlässt
eingabe.parentElement.addEventListener("focusout", (ereignis) => {
  if (!ereignis.currentTarget.contains(ereignis.relatedTarget)) setTimeout(() => vorschlaegeZeigen([]), 150);
});
$("suche").addEventListener("submit", (ereignis) => { ereignis.preventDefault(); suchen(); });
await start();
