import { useEffect, useRef } from "react";

export type DataScope =
  | "documents"
  | "courses"
  | "syllabus"
  | "pyq"
  | "knowledge"
  | "reading"
  | "notebooks";

const EVENT_NAME = "scholar:data-changed";

export function emitDataChanged(...scopes: DataScope[]): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent<DataScope[]>(EVENT_NAME, { detail: scopes }));
}

export function useDataRefresh(scopes: DataScope[], onRefresh: () => void): void {
  const cbRef = useRef(onRefresh);
  cbRef.current = onRefresh;
  const scopeKey = scopes.join(",");

  useEffect(() => {
    const allowed = new Set(scopeKey.split(",") as DataScope[]);
    const handler = (ev: Event) => {
      const detail = (ev as CustomEvent<DataScope[]>).detail ?? [];
      if (detail.some((s) => allowed.has(s))) {
        cbRef.current();
      }
    };
    window.addEventListener(EVENT_NAME, handler);
    return () => window.removeEventListener(EVENT_NAME, handler);
  }, [scopeKey]);
}
