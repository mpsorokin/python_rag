"use strict";
const el = id => document.getElementById(id);
const variants = ["A", "B"].map((letter, i) => {
  const box = el("variant").content.firstElementChild.cloneNode(true);
  box.querySelector("legend").textContent = "Конфигурация " + letter;
  box.elements.mode.value = i ? "hybrid" : "vector";
  box.elements.rerank.checked = Boolean(i);
  el("variants").append(box);
  return box.elements;
});

let token, spaces = [], epoch = 0;
const hint = el("hint").textContent;
function reset() {
  epoch++;
  el("run").disabled = !el("workspace").value;
  el("results").replaceChildren();
  el("status").textContent = "";
}
function selectSpace() {
  const space = spaces.find(s => s.id === el("workspace").value);
  const readonly = space && space.role !== "owner";
  for (const fields of variants) {
    fields.mode.disabled = fields.rerank.disabled = fields.rewrite.disabled = Boolean(readonly);
    fields.multi.disabled = fields.graph.disabled = Boolean(readonly);
    if (readonly) {
      fields.mode.value = space.settings.search_mode;
      fields.rerank.checked = space.settings.reranking_enabled;
      fields.rewrite.checked = space.settings.query_rewriting_enabled;
      fields.multi.checked = space.settings.multi_query_enabled;
      fields.graph.checked = space.settings.graph_retrieval;
    }
  }
  el("hint").textContent = readonly ? "Доступно сравнение Top K. Менять методы может владелец." : hint;
  reset();
}
el("workspace").onchange = selectSpace;
el("compare").oninput = reset;
el("clear").onclick = () => {
  token = null;
  spaces = [];
  el("workspace").replaceChildren(new Option("Подключитесь к API", ""));
  el("compare").reset();
  el("connect").hidden = false;
  el("clear").hidden = true;
  selectSpace();
};
async function api(path, body) {
  const res = await fetch("../api/v1/workspaces" + path, {
    method: body ? "POST" : "GET",
    headers: {Authorization: "Bearer " + token, "Content-Type": "application/json"},
    body: JSON.stringify(body), cache: "no-store", redirect: "error"
  });
  const result = await res.json();
  if (!res.ok) throw new Error(res.status + " · " + (result.error?.message || res.statusText));
  return result;
}
el("connect").onsubmit = async event => {
  event.preventDefault();
  token = el("token").value.trim().replace(/^Bearer\s+/i, "");
  el("token").value = "";
  event.submitter.disabled = true;
  reset();
  try {
    spaces = [];
    for (let page = 1; ; page++) {
      const data = await api("?page_size=100&page=" + page);
      spaces.push(...data.items);
      if (!data.items.length || spaces.length >= data.total) break;
    }
    if (!spaces.length) throw new Error("Сначала создайте пространство через API.");
    el("workspace").replaceChildren(...spaces.map(s => new Option(s.name + " · " + s.role, s.id)));
    el("connect").hidden = true;
    el("clear").hidden = false;
    selectSpace();
  } catch (e) {
    token = null;
    el("status").textContent = e.message;
  } finally { event.submitter.disabled = false; }
};

function append(parent, tag, text) {
  const child = document.createElement(tag);
  child.textContent = text;
  parent.append(child);
  return child;
}
async function showImage(button, hit) {
  button.disabled = true;
  try {
    const response = await fetch("../api/v1/documents/" + hit.document_id + "/image", {
      headers: {Authorization: "Bearer " + token}, redirect: "error", cache: "no-store"
    });
    if (!response.ok) throw new Error();
    const image = new Image();
    image.alt = hit.filename;
    const url = URL.createObjectURL(await response.blob());
    image.onload = image.onerror = () => URL.revokeObjectURL(url);
    image.src = url;
    button.replaceWith(image);
  } catch {
    button.textContent = "Не удалось получить оригинал";
    button.disabled = false;
  }
}
function render(result, other, label) {
  const panel = append(el("results"), "article", "");
  append(panel, "h2", label + " · " + (result.search_mode || "Ошибка"));
  if (result instanceof Error) {
    append(panel, "p", result.message).className = "error";
    return;
  }
  append(panel, "p", result.items.length + " фрагм. · " + result.timings_ms.total.toFixed(1) + " мс");
  append(panel, "small", Object.entries(result.timings_ms).filter(([k]) => k !== "total")
    .map(([k, ms]) => k + " " + ms.toFixed(1) + " мс").join(" · "));
  if (result.search_mode !== "keyword") append(panel, "small", result.embedding_model +
    (result.exact_fallback ? " · точный поиск" : ""));
  if (result.rewritten_query) append(panel, "p", "После rewriting — " + result.rewritten_query);
  append(panel, "small", result.strategy_steps.join(" → "));
  for (const q of result.additional_queries) append(panel, "p", "Доп. поиск · " + q);
  for (const edge of result.graph.slice(0, 12)) append(panel, "small", edge.source + " ↔ " + edge.target);
  if (result.degraded.length) append(panel, "p", "Сбой этапа — " + result.degraded.join(", ")).className = "error";
  for (const hit of result.items) {
    const peer = other.items?.find(item => item.chunk_id === hit.chunk_id);
    const block = append(panel, "details", "");
    block.open = hit.rank === 1;
    const title = append(block, "summary", "#" + hit.rank + " " + hit.filename + " · " + hit.chunk_index);
    append(title, "small", Object.entries(hit.ranks).map(([k, rank]) => k + " " + (rank ?? "–")).join(" · "));
    append(title, "small", "score " + hit.score.toPrecision(4) +
      (other.items ? " · " + (peer ? "в другой выдаче #" + peer.rank : "только " + label) : ""));
    append(block, "small", [hit.section_title, hit.page_number && "стр. " + hit.page_number,
      hit.token_count + " ток.", hit.chunk_id].filter(Boolean).join(" · "));
    append(block, "div", hit.content);
    if (/\.(png|jpe?g)$/i.test(hit.filename)) {
      const button = append(block, "button", "Показать оригинал");
      button.onclick = () => showImage(button, hit);
    }
  }
}
el("compare").onsubmit = async event => {
  event.preventDefault();
  reset();
  const query = el("query").value.trim();
  if (!query) { el("status").textContent = "Введите запрос."; return; }
  const run = epoch;
  el("run").disabled = true;
  el("status").textContent = "Ищем фрагменты…";
  const name = el("filename").value.trim();
  const [a, b] = await Promise.all(variants.map(fields =>
    api("/" + el("workspace").value + "/retrieve", {
      query, top_k: Number(fields.k.value), filters: name ? {filename: name} : {},
      options: fields.mode.disabled ? undefined : {
        search_mode: fields.mode.value, reranking_enabled: fields.rerank.checked,
        query_rewriting_enabled: fields.rewrite.checked,
        multi_query_enabled: fields.multi.checked, graph_retrieval: fields.graph.checked
      }
    }).catch(error => error)
  ));
  if (epoch !== run) return;
  el("run").disabled = false;
  el("status").textContent = a.items && b.items ?
    "Общих фрагментов — " + a.items.filter(x => b.items.some(y => x.chunk_id === y.chunk_id)).length +
    ". Сравнивайте позиции, у разных методов свои шкалы score. Время учитывает кеш." : "";
  render(a, b, "A");
  render(b, a, "B");
};
