import { useEffect, useState } from "react";
import { toast } from "@/app/lib/toast";
import { api, type ConceptInspector } from "../../lib/api";

export function useConcept(conceptId: string | null) {
  const [concept, setConcept] = useState<ConceptInspector | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<Error | null>(null);

  useEffect(() => {
    if (!conceptId) {
      setConcept(null);
      setLoading(false);
      setError(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setConcept(null);
    api
      .getConcept(conceptId)
      .then((c) => {
        if (!cancelled) setConcept(c);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err : new Error(String(err)));
          toast.error(err instanceof Error ? err.message : "Failed to load concept");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [conceptId]);

  return { concept, loading, error };
}
