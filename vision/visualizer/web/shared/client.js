export const byId = id => document.getElementById(id);

export const phaseNames = {
  standalone: "Standalone",
  setup: "Board Setup",
  start: "Opening Complete",
  gameplay: "In Play",
  "pre-setup": "Before Board Setup",
  "before-start": "Before Opening Complete",
};

export function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

export function notice(message = "", error = false) {
  const element = byId("notice");
  element.textContent = message;
  element.hidden = !message;
  element.classList.toggle("error", error);
}

export async function request(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const body = await response.json();
    throw new Error(body.error ?? "The local server could not complete the request.");
  }
  return response;
}

export async function get(path, query = {}) {
  const params = new URLSearchParams(query);
  return (await request(path + "?" + params)).json();
}

export async function post(path, data) {
  return (await request(path, {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify(data)})).json();
}

export function fill(menu, entries, placeholder, preferred) {
  const value = preferred ?? menu.value;
  menu.replaceChildren();
  if (placeholder !== null) menu.add(new Option(placeholder, ""));
  for (const [id, title] of entries) menu.add(new Option(title, id));
  if ([...menu.options].some(option => option.value === value)) menu.value = value;
}

export function markPage() {
  const current = document.querySelector('.page-links a[href="/' + document.body.dataset.page + '"]');
  current?.setAttribute("aria-current", "page");
}
