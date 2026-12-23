
export const BASE: string = (import.meta as any).env?.VITE_API_BASE_URL ?? "";

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, init);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      if (Array.isArray(body.detail)) {
        detail = body.detail.map((e: any) => `${e.loc?.join(".") || "Field"}: ${e.msg}`).join(", ");
      } else {
        detail = body.detail ?? detail;
      }
    } catch {
      /* non-JSON error body */
    }
    throw new Error(detail);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const fetcher = (url: string) => request<any>(url);

export function json(body: unknown): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

export async function consumeSSEStream(
  body: ReadableStream<Uint8Array>,
  onEvent: (evt: any) => void,
): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const emitFrame = (raw: string) => {
    const line = raw.split("\n").find((l) => l.startsWith("data:"));
    if (!line) return;
    let evt: any;
    try {
      evt = JSON.parse(line.slice(5).trim());
    } catch {
      return;
    }
    onEvent(evt);
  };

  const drainFrames = (flushAll = false) => {
    buffer = buffer.replace(/\r\n/g, "\n");
    let idx: number;
    while ((idx = buffer.indexOf("\n\n")) >= 0) {
      const raw = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      emitFrame(raw);
    }
    if (flushAll && buffer.trim()) {
      emitFrame(buffer);
      buffer = "";
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      buffer += decoder.decode();
      drainFrames(true);
      break;
    }
    buffer += decoder.decode(value, { stream: true });
    drainFrames();
  }
}
