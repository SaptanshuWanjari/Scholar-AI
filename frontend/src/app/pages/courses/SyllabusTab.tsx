import { useCallback, useEffect, useState } from "react";
import { emitDataChanged, useDataRefresh } from "@/app/lib/dataEvents";
import { ChevronDown, ChevronRight, Plus, Save, Trash2, Loader2, BookOpen, Target } from "lucide-react";
import { toast } from "@/app/lib/toast";
import { PaperCard, PaperPanel } from "@/paper-ui/core";
import { PaperButton, GhostButton, IconButton } from "@/paper-ui/components/buttons";
import { Pill, PaperBadge } from "@/paper-ui/components/badges";
import { PaperInput, PaperTextarea, PaperSelect } from "@/paper-ui/components/inputs";
import {
  PaperTable,
  TableHeader,
  PaperTh,
  TableRow,
  TableCell,
} from "@/paper-ui/components/tables";
import { UploadZone } from "../../components/UploadZone";
import {
  api,
  type SyllabusUnit,
  type CourseOutcomeInput,
} from "../../lib/api";

const BLOOM_OPTIONS = [
  { value: "", label: "None" },
  { value: "BL1", label: "BL1" },
  { value: "BL2", label: "BL2" },
  { value: "BL3", label: "BL3" },
  { value: "BL4", label: "BL4" },
  { value: "BL5", label: "BL5" },
  { value: "BL6", label: "BL6" },
];

interface SyllabusTabProps {
  courseName: string;
}

export function SyllabusTab({ courseName }: SyllabusTabProps) {
  const [units, setUnits] = useState<SyllabusUnit[]>([]);
  const [outcomes, setOutcomes] = useState<CourseOutcomeInput[]>([]);
  const [loading, setLoading] = useState(true);
  const [savingOutcomes, setSavingOutcomes] = useState(false);
  const [expandedUnits, setExpandedUnits] = useState<Record<number, boolean>>({});

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [u, cos] = await Promise.all([
        api.getSyllabusUnits(courseName),
        api.getCourseOutcomes(courseName),
      ]);
      setUnits(u);
      setOutcomes(
        cos.map((c) => ({
          code: c.code,
          description: c.description,
          targetBloom: c.targetBloom ?? "",
        })),
      );
      if (u.length > 0) {
        setExpandedUnits((prev) =>
          Object.keys(prev).length === 0 ? { [u[0].id]: true } : prev,
        );
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Failed to load syllabus & COs");
    } finally {
      setLoading(false);
    }
  }, [courseName]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  useDataRefresh(["syllabus", "documents"], () => {
    void loadData();
  });

  const handleUploadSyllabus = async (file: File) => {
    const res = await api.uploadCourseSyllabus(courseName, file);
    toast.success(`Extracted ${res.units} units and ${res.outcomes} outcomes`, {
      description: res.filename,
    });
  };

  const toggleUnit = (id: number) => {
    setExpandedUnits((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const handleAddOutcome = () => {
    const nextNum = outcomes.length + 1;
    setOutcomes((prev) => [
      ...prev,
      { code: `CO${nextNum}`, description: "", targetBloom: "BL2" },
    ]);
  };

  const handleUpdateOutcome = (
    idx: number,
    patch: Partial<CourseOutcomeInput>,
  ) => {
    setOutcomes((prev) =>
      prev.map((item, i) => (i === idx ? { ...item, ...patch } : item)),
    );
  };

  const handleRemoveOutcome = (idx: number) => {
    setOutcomes((prev) => prev.filter((_, i) => i !== idx));
  };

  const handleSaveOutcomes = async () => {
    const valid = outcomes.filter((o) => o.code.trim().length > 0);
    setSavingOutcomes(true);
    try {
      const saved = await api.putCourseOutcomes(
        courseName,
        valid.map((o) => ({
          code: o.code.trim().toUpperCase(),
          description: o.description.trim(),
          targetBloom: o.targetBloom || null,
        })),
      );
      setOutcomes(
        saved.map((c) => ({
          code: c.code,
          description: c.description,
          targetBloom: c.targetBloom ?? "",
        })),
      );
      toast.success("Course outcomes saved");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Failed to save outcomes");
    } finally {
      setSavingOutcomes(false);
    }
  };

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      {/* Left Panel: Syllabus Upload & Units Accordion */}
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <BookOpen className="size-4 text-ink-muted" />
            <h2 className="font-architect text-base font-semibold text-ink">
              Syllabus Units
            </h2>
          </div>
          <PaperBadge tone="ink">{units.length} units</PaperBadge>
        </div>

        <UploadZone
          onUploadFile={handleUploadSyllabus}
          onBatchComplete={() => void loadData()}
          accept=".pdf,.md,.markdown,.txt"
          multiple={false}
          showDocTypeSelector={false}
          label="Upload course syllabus"
          description="PDF, Markdown or plain text — extracts units & COs"
        />

        {loading && units.length === 0 ? (
          <div className="flex items-center gap-2 py-6 text-sm text-ink-muted font-kalam">
            <Loader2 className="size-4 animate-spin" /> Loading syllabus units…
          </div>
        ) : units.length === 0 ? (
          <PaperPanel className="p-5 text-center">
            <p className="font-kalam text-sm text-ink-muted">
              No syllabus units extracted yet. Upload a syllabus file above to populate units.
            </p>
          </PaperPanel>
        ) : (
          <div className="space-y-2.5">
            {units.map((u) => {
              const isOpen = !!expandedUnits[u.id];
              return (
                <PaperCard key={u.id} className="overflow-hidden border border-border">
                  <GhostButton
                    type="button"
                    onClick={() => toggleUnit(u.id)}
                    className="flex h-auto w-full items-center justify-between gap-3 px-4 py-3 text-left"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      {isOpen ? (
                        <ChevronDown className="size-4 shrink-0 text-ink-muted" />
                      ) : (
                        <ChevronRight className="size-4 shrink-0 text-ink-muted" />
                      )}
                      <span className="font-architect text-sm font-semibold text-ink truncate">
                        Unit {u.unitNumber}: {u.title}
                      </span>
                    </div>
                    <PaperBadge tone="ink" className="shrink-0">
                      {u.topics?.length ?? 0} topics
                    </PaperBadge>
                  </GhostButton>
                  {isOpen && (
                    <PaperPanel className="border-t border-border/70 px-4 py-3 space-y-2.5">
                      {u.summary && (
                        <p className="font-kalam text-sm text-ink-muted leading-relaxed">
                          {u.summary}
                        </p>
                      )}
                      {u.topics && u.topics.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {u.topics.map((t, idx) => (
                            <Pill key={`${u.id}-t-${idx}`} tone="lavender">
                              {t}
                            </Pill>
                          ))}
                        </div>
                      )}
                    </PaperPanel>
                  )}
                </PaperCard>
              );
            })}
          </div>
        )}
      </div>

      {/* Right Panel: Editable Course Outcomes Table */}
      <div className="space-y-4">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Target className="size-4 text-ink-muted" />
            <h2 className="font-architect text-base font-semibold text-ink">
              Course Outcomes (COs)
            </h2>
          </div>
          <div className="flex items-center gap-2">
            <GhostButton size="sm" onClick={handleAddOutcome}>
              <Plus className="size-3.5" /> Add CO
            </GhostButton>
            <PaperButton
              size="sm"
              tone="dark"
              onClick={handleSaveOutcomes}
              disabled={savingOutcomes}
            >
              {savingOutcomes ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Save className="size-3.5" />
              )}
              Save Outcomes
            </PaperButton>
          </div>
        </div>

        <PaperCard className="overflow-hidden border border-border">
          {outcomes.length === 0 ? (
            <div className="p-6 text-center space-y-2">
              <p className="font-kalam text-sm text-ink-muted">
                No course outcomes defined yet. Add one manually or upload a syllabus containing COs.
              </p>
              <GhostButton size="sm" onClick={handleAddOutcome}>
                <Plus className="size-3.5" /> Add CO1
              </GhostButton>
            </div>
          ) : (
            <PaperTable>
              <TableHeader>
                <TableRow>
                  <PaperTh className="w-24">Code</PaperTh>
                  <PaperTh>Description</PaperTh>
                  <PaperTh className="w-28">Target Bloom</PaperTh>
                  <PaperTh className="w-10" />
                </TableRow>
              </TableHeader>
              <tbody>
                {outcomes.map((co, idx) => (
                  <TableRow key={idx} className="align-top">
                    <TableCell className="p-2">
                      <PaperInput
                        value={co.code}
                        onChange={(e) =>
                          handleUpdateOutcome(idx, { code: e.target.value })
                        }
                        placeholder="CO1"
                        aria-label={`CO code row ${idx + 1}`}
                        className="h-8 text-xs"
                      />
                    </TableCell>
                    <TableCell className="p-2">
                      <PaperTextarea
                        rows={2}
                        value={co.description}
                        onChange={(e) =>
                          handleUpdateOutcome(idx, { description: e.target.value })
                        }
                        placeholder="Describe what students should be able to do…"
                        aria-label={`CO description row ${idx + 1}`}
                        className="text-xs"
                      />
                    </TableCell>
                    <TableCell className="p-2">
                      <PaperSelect
                        value={co.targetBloom ?? ""}
                        onChange={(v) =>
                          handleUpdateOutcome(idx, { targetBloom: v })
                        }
                        options={BLOOM_OPTIONS}
                        placeholder="Bloom"
                      />
                    </TableCell>
                    <TableCell className="p-2 text-center">
                      <IconButton
                        label="Remove CO"
                        onClick={() => handleRemoveOutcome(idx)}
                        className="size-8 text-ink-muted hover:text-danger"
                      >
                        <Trash2 className="size-3.5" />
                      </IconButton>
                    </TableCell>
                  </TableRow>
                ))}
              </tbody>
            </PaperTable>
          )}
        </PaperCard>
      </div>
    </div>
  );
}
