import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router";
import {
  RefreshCw,
  GraduationCap,
  FileText,
  TrendingUp,
  TrendingDown,
  Minus,
  Layers,
  ListChecks,
  NotebookPen,
  Search,
  AlertTriangle,
  Trash2,
  BookOpen,
  FileSearch,
  Columns2,
  Pencil,
  Save,
  Share2,
  X,
  ShieldCheck,
  Loader2,
  ChevronDown,
  ChevronRight,
  Repeat,
} from "lucide-react";
import { toast } from "@/app/lib/toast";

// paper-ui replacements
import { Container } from "@/paper-ui/components/layout/Container";
import { MetricCard as PaperMetricCard } from "@/paper-ui/components/cards";
import { PaperButton, GhostButton } from "@/paper-ui/components/buttons";
import { PaperBadge, Pill } from "@/paper-ui/components/badges";
import { Tabs } from "@/paper-ui/components/navigation";
import { SketchProgress } from "@/paper-ui/components/progress";
import {
  PaperInput,
  PaperTextarea,
} from "@/paper-ui/components/inputs/PaperInput";
import { PaperSelect } from "@/paper-ui/components/inputs/PaperSelect";
import { PaperDrawer } from "@/paper-ui/components/dialogs/PaperDrawer";
import {
  PaperSheetCard,
  PaperH1,
  PaperCard,
  PaperPanel,
} from "@/paper-ui/core";
import { UploadZone } from "../components/UploadZone";
import { api } from "../lib/api";
import type { PaperAuditResult, PyqAnalysis as PyqAnalysisData, PyqQuestion, PyqTopicFreq } from "../lib/api";
import type { Course } from "../lib/types";
import { usePyqStore } from "../stores/usePyqStore";
import { useExamStore } from "../stores/useExamStore";
import { useQuizStore } from "../stores/useQuizStore";
import { useRevisionStore } from "../stores/useRevisionStore";

const ACCENT = "#4f4d7a";

function TrendIcon({ trend }: { trend: string }) {
  if (trend === "Increasing")
    return <TrendingUp className="size-3.5 text-success" />;
  if (trend === "Decreasing")
    return <TrendingDown className="size-3.5 text-danger" />;
  return <Minus className="size-3.5 text-muted-foreground" />;
}

function Stars({ n }: { n: number }) {
  return (
    <span className="text-warning" title={`${n}/5`}>
      {"★".repeat(n)}
      <span className="text-muted-foreground/30">
        {"★".repeat(Math.max(0, 5 - n))}
      </span>
    </span>
  );
}

function Accuracy({ value }: { value: number | null }) {
  if (value == null)
    return (
      <span className="text-xs text-muted-foreground/60">Not practiced</span>
    );
  const tone =
    value >= 75 ? "text-success" : value >= 50 ? "text-warning" : "text-danger";
  return <span className={`font-medium ${tone}`}>{value}%</span>;
}

export function PyqAnalysis() {
  const navigate = useNavigate();
  const course = usePyqStore((s) => s.course);
  const analysis = usePyqStore((s) => s.analysis);
  const papers = usePyqStore((s) => s.papers);
  const loading = usePyqStore((s) => s.loading);
  const selectCourse = usePyqStore((s) => s.selectCourse);
  const refresh = usePyqStore((s) => s.refresh);
  const setField = usePyqStore((s) => s.setField);
  const syncToKG = usePyqStore((s) => s.syncToKG);

  const [courses, setCourses] = useState<Course[]>([]);
  const [activeSubTab, setActiveSubTab] = useState<"overview" | "coverage" | "bloom">("overview");

  useEffect(() => {
    let active = true;
    api
      .listCourses()
      .then((cs) => {
        if (!active) return;
        setCourses(cs);
        if (cs.length && !course) selectCourse(cs[0].name);
      })
      .catch(() => { });
    return () => {
      active = false;
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- Generate-asset helpers (seed the target store, then navigate) ----
  const seedExam = () => {
    if (!analysis) return;
    const top = analysis.topicFrequency
      .slice(0, 5)
      .map((t) => t.topic)
      .join(", ");
    useExamStore.getState().reset();
    useExamStore.getState().setField("topic", top || course);
    useExamStore.getState().setField("course", course);
    useExamStore.getState().setField("pyqCourse", course);
    useExamStore
      .getState()
      .setField("difficulty", analysis.summary.avgDifficulty || "Medium");
    useExamStore.getState().setField("types", ["mcq", "short"]);
    toast.message("Generating Mock Exam", {
      description: "Configured from PYQ trends.",
    });
    navigate("/exam");
    setTimeout(() => {
      useExamStore.getState().generate();
    }, 100);
  };
  const genQuiz = (topic: string) => {
    useQuizStore.getState().setField("topic", topic);
    useQuizStore.getState().setField("course", course);
    navigate("/quiz");
  };
  const genRevision = (topic: string) => {
    useRevisionStore.getState().setField("topic", topic);
    useRevisionStore.getState().setField("course", course);
    navigate("/revision");
  };
  const genFlashcards = (topic: string) => {
    navigate(
      `/flashcards?topic=${encodeURIComponent(topic)}&course=${encodeURIComponent(course)}`,
    );
  };

  const handleSyncKG = async () => {
    const result = await syncToKG();
    if (result) {
      toast.success("Synced to Knowledge Graph", {
        description: `${result.created} topics added, ${result.updated} updated.`,
      });
    }
  };

  const handleUploadFile = async (file: File) => {
    const courseName = usePyqStore.getState().course;
    if (!courseName) throw new Error("Select a course first");
    const res = await api.uploadPyqPaper(file, courseName);
    toast.success(
      `Extracted ${res.extracted} questions from ${res.paper.title}`,
    );
  };

  const handleBatchComplete = () => {
    refresh();
  };

  const hasData = !!analysis && analysis.totalQuestions > 0;

  return (
    <div className="h-full w-full overflow-y-auto scroll-smooth">
      <Container className="max-w-6xl py-6 font-kalam text-ink">
        {/* Header */}
        <div className="mb-8 flex flex-wrap items-start justify-between gap-4">
          <div>
            {hasData && (
              <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted-foreground">
                <span>
                  Analyzed: <b>{analysis!.papers}</b> papers
                </span>
                {analysis!.yearsLabel && (
                  <span>
                    Years: <b>{analysis!.yearsLabel}</b>
                  </span>
                )}
                <span>
                  Questions: <b>{analysis!.totalQuestions}</b>
                </span>
              </div>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="w-44">
              <PaperSelect
                value={course ?? undefined}
                onChange={(v) => selectCourse(v)}
                options={courses.map((c) => ({ value: c.name, label: c.name }))}
                placeholder="Select course"
              />
            </div>
            <GhostButton
              onClick={() => refresh()}
              disabled={!course || loading}
            >
              <RefreshCw
                className={`size-4 ${loading ? "animate-spin" : ""}`}
              />
            </GhostButton>

            {hasData && (
              <>
                <GhostButton size="sm" onClick={handleSyncKG}>
                  <Share2 className="size-4" /> Sync to KG
                </GhostButton>
                <PaperButton size="sm" onClick={seedExam}>
                  <GraduationCap className="size-4" /> Generate Mock Exam
                </PaperButton>
              </>
            )}
          </div>
        </div>

        {course && (
          <UploadZone
            onUploadFile={handleUploadFile}
            onBatchComplete={handleBatchComplete}
            multiple={false}
            showDocTypeSelector={false}
            label="Upload previous year question papers"
            description="PDF, Markdown or plain text — we'll extract questions, topics, and patterns."
          />
        )}

        {!course && (
          <p className="text-sm text-muted-foreground">
            Create a course first to analyze its papers.
          </p>
        )}

        {hasData && (
          <div className="pt-5 space-y-6">
            <Tabs
              items={[
                { key: "overview", label: "Overview & Topics" },
                { key: "coverage", label: "Syllabus & CO Coverage" },
                { key: "bloom", label: "Bloom & Repeats" },
              ]}
              active={activeSubTab}
              onChange={(k) => setActiveSubTab(k as typeof activeSubTab)}
              markerColor={ACCENT}
            />

            {activeSubTab === "overview" && (
              <div className="space-y-8">
                <SummaryCards a={analysis!} />
                <div className="grid gap-6 lg:grid-cols-2">
                  <TopicFrequency
                    rows={analysis!.topicFrequency}
                    onOpen={(t) => setField("selectedTopic", t)}
                    onQuiz={genQuiz}
                    onNotes={genRevision}
                    onFlashcards={genFlashcards}
                  />
                  <QuestionPatterns />
                </div>
                <div className="grid gap-6 lg:grid-cols-2">
                  <YearTimeline trends={analysis!.yearTrends} />
                  <DifficultyDistribution dist={analysis!.difficulty} />
                </div>
                <div className="grid gap-6 lg:grid-cols-2">
                  <MarksDistribution dist={analysis!.marksDistribution} />
                  <DifferenceSuggestions />
                </div>
                <RevisionRisk
                  onExam={seedExam}
                  onNotes={genRevision}
                  onFlashcards={genFlashcards}
                />
                <ExamReadiness a={analysis!} />
                <QuestionExplorer />
                <PaperList papers={papers} onAuditDone={() => refresh()} />
              </div>
            )}

            {activeSubTab === "coverage" && (
              <SyllabusCoCoverageTab analysis={analysis!} />
            )}

            {activeSubTab === "bloom" && (
              <BloomAndRepeatsTab analysis={analysis!} />
            )}
          </div>
        )}

        <TopicDrawer
          onQuiz={genQuiz}
          onNotes={genRevision}
          onFlashcards={genFlashcards}
          onExam={seedExam}
        />
      </Container>
    </div>
  );
}

/* ---------------- Summary cards ---------------- */

function SummaryCards({
  a,
}: {
  a: NonNullable<ReturnType<typeof usePyqStore.getState>["analysis"]>;
}) {
  const s = a.summary;
  const cards = [
    {
      label: "Topics Identified",
      value: s.topicsIdentified ?? 0,
      icon: Layers,
      color: "text-violet",
    },
    {
      label: "Recurring Topics",
      value: s.recurringTopics ?? 0,
      icon: RefreshCw,
      color: "text-cyan",
    },
    { label: "Question Types", value: s.questionTypes ?? 0, icon: ListChecks, color: "text-warning" },
    {
      label: "Avg Difficulty",
      value: s.avgDifficulty ?? "—",
      icon: AlertTriangle,
      color: "text-danger",
    },
    { label: "Coverage", value: `${s.coverage ?? 0}%`, icon: BookOpen, color: "text-success" },
    {
      label: "Exam Readiness",
      value: `${s.readiness ?? 0}%`,
      icon: GraduationCap,
      color: "text-violet",
    },
  ];
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      {cards.map((c) => (
        <PaperMetricCard
          key={c.label}
          label={c.label}
          value={c.value}
          icon={<c.icon className={`size-5 ${c.color}`} />}
        />
      ))}
    </div>
  );
}

/* ---------------- Topic frequency table ---------------- */

function TopicFrequency({
  rows,
  onOpen,
  onQuiz,
  onNotes,
  onFlashcards,
}: {
  rows: PyqTopicFreq[];
  onOpen: (t: string) => void;
  onQuiz: (t: string) => void;
  onNotes: (t: string) => void;
  onFlashcards: (t: string) => void;
}) {
  return (
    <PaperCard className="rounded-2xl border border-border bg-card p-5">
      <h3 className="mb-3 text-sm font-semibold uppercase tracking-wider text-violet/80">
        Topic Frequency
      </h3>
      <div className="max-h-[420px] overflow-y-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-violet/70">
            <tr className="border-b border-border">
              <th className="py-2 font-medium">Topic</th>
              <th className="py-2 font-medium">Occ.</th>
              <th className="py-2 font-medium">Trend</th>
              <th className="py-2 font-medium">Importance</th>
              <th className="py-2 font-medium">Accuracy</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr
                key={r.topic}
                className="border-b border-border/50 last:border-0"
              >
                <td className="py-2">
                  <button
                    className="text-left font-medium hover:text-violet"
                    onClick={() => onOpen(r.topic)}
                  >
                    {r.topic}
                  </button>
                </td>
                <td className="py-2">{r.occurrences}</td>
                <td className="py-2">
                  <TrendIcon trend={r.trend} />
                </td>
                <td className="py-2">
                  <Stars n={r.importance} />
                </td>
                <td className="py-2">
                  <Accuracy value={r.accuracy} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </PaperCard>
  );
}

/* ---------------- Question patterns ---------------- */

function QuestionPatterns() {
  const patterns = usePyqStore((s) => s.analysis?.patterns ?? []);
  const selected = usePyqStore((s) => s.selectedPattern);
  const setField = usePyqStore((s) => s.setField);
  const active = patterns.find((p) => p.type === selected);
  return (
    <PaperCard className="rounded-2xl border border-border bg-card p-5">
      <h3 className="mb-3 text-sm font-semibold uppercase tracking-wider text-violet/80">
        Question Patterns
      </h3>
      <div className="grid grid-cols-2 gap-2">
        {patterns.map((p) => (
          <PaperButton
            key={p.type}
            className={selected === p.type ? "border-violet/30 bg-violet/5" : ""}
            onClick={() =>
              setField("selectedPattern", selected === p.type ? null : p.type)
            }
          >
            <div className={`font-display font-kalam text-xl ${selected === p.type ? "text-violet" : ""}`}>{p.pct}%</div>
            <div className={`text-xs ${selected === p.type ? "text-violet/70" : "text-muted-foreground"}`}>{p.label}</div>
          </PaperButton>
        ))}
      </div>
      {active && (
        <div className="mt-4 space-y-2 ">
          <p className="text-xs font-medium text-muted-foreground">Examples</p>
          {active.examples.map((ex, i) => (
            <p key={i} className="text-sm text-foreground/80">
              • {ex}
            </p>
          ))}
        </div>
      )}
    </PaperCard>
  );
}

/* ---------------- Year timeline ---------------- */

function YearTimeline({
  trends,
}: {
  trends: { topic: string; years: { year: number; count: number }[] }[];
}) {
  const maxCount = useMemo(
    () => Math.max(1, ...trends.flatMap((t) => t.years.map((y) => y.count))),
    [trends],
  );
  return (
    <PaperCard className="rounded-2xl border border-border bg-card p-5">
      <h3 className="mb-3 text-sm font-semibold uppercase tracking-wider text-violet/80">
        Topic Trend Timeline
      </h3>
      {trends.length === 0 && (
        <p className="text-sm text-muted-foreground">
          No year data in these papers.
        </p>
      )}
      <div className="space-y-3">
        {trends.map((t) => (
          <div key={t.topic}>
            <div className="mb-1 text-sm font-medium">{t.topic}</div>
            <div className="flex items-end gap-2">
              {t.years.map((y) => (
                <div key={y.year} className="flex flex-col items-center gap-1">
                  <div
                    className="w-6 rounded-t bg-violet/70"
                    style={{ height: `${8 + (y.count / maxCount) * 40}px` }}
                    title={`${y.count} question(s)`}
                  />
                  <span className="text-[10px] text-muted-foreground">
                    {y.year}
                  </span>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </PaperCard>
  );
}

/* ---------------- Difficulty distribution ---------------- */

function DifficultyDistribution({
  dist,
}: {
  dist: { level: string; count: number }[];
}) {
  const total = Math.max(
    1,
    dist.reduce((a, d) => a + d.count, 0),
  );
  const tone: Record<string, string> = {
    Easy: "bg-success",
    Medium: "bg-warning",
    Hard: "bg-danger",
  };
  return (
    <PaperCard className="rounded-2xl border border-border bg-card p-5">
      <h3 className="mb-3 text-sm font-semibold uppercase tracking-wider text-violet/80">
        Difficulty Distribution
      </h3>
      <div className="space-y-3">
        {dist.map((d) => (
          <div key={d.level}>
            <div className="mb-1 flex justify-between text-sm">
              <span>{d.level}</span>
              <span className="text-muted-foreground">{d.count}</span>
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-muted">
              <div
                className={`h-full ${tone[d.level] ?? "bg-violet"}`}
                style={{ width: `${(d.count / total) * 100}%` }}
              />
            </div>
          </div>
        ))}
      </div>
    </PaperCard>
  );
}

/* ---------------- Marks distribution ---------------- */

function MarksDistribution({
  dist,
}: {
  dist: { marks: number; count: number }[];
}) {
  const total = Math.max(
    1,
    dist.reduce((a, d) => a + d.count, 0),
  );
  return (
    <PaperCard className="rounded-2xl border border-border bg-card p-5">
      <h3 className="mb-3 text-sm font-semibold uppercase tracking-wider text-violet/80">
        Marks Distribution
      </h3>
      {dist.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No marks data in these papers.
        </p>
      ) : (
        <div className="space-y-3">
          {dist.map((d) => (
            <div key={d.marks}>
              <div className="mb-1 flex justify-between text-sm">
                <span>{d.marks} marks</span>
                <span className="text-muted-foreground">{d.count}</span>
              </div>
              <div className="h-2 overflow-hidden rounded-full bg-muted">
                <div
                  className="h-full bg-violet/70"
                  style={{ width: `${(d.count / total) * 100}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      )}
    </PaperCard>
  );
}

/* ---------------- Difference suggestions ---------------- */

function DifferenceSuggestions() {
  const differences = usePyqStore((s) => s.differences);
  const navigate = useNavigate();
  return (
    <PaperCard className="rounded-2xl border border-border bg-card p-5">
      <h3 className="mb-1 text-sm font-semibold uppercase tracking-wider text-violet/80">
        Comparison Suggestions
      </h3>
      <p className="mb-3 text-xs text-muted-foreground">
        Recurring "X vs Y" comparisons mined from past papers.
      </p>
      {differences.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No comparison questions detected yet.
        </p>
      ) : (
        <div className="space-y-2">
          {differences.map((d, i) => (
            <button
              key={i}
              onClick={() =>
                navigate(
                  `/differences?a=${encodeURIComponent(d.a)}&b=${encodeURIComponent(d.b)}`,
                )
              }
              className="flex w-full items-center justify-between gap-2 rounded-lg border border-border p-3 text-left hover:border-foreground/20"
              title={d.example}
            >
              <span className="text-sm">
                <b>{d.a}</b> <span className="text-muted-foreground">vs</span>{" "}
                <b>{d.b}</b>
              </span>
              <span className="flex items-center gap-2 text-xs text-muted-foreground">
                {d.count > 1 && (
                  <PaperBadge className="text-xs">{d.count}×</PaperBadge>
                )}
                <Columns2 className="size-4 text-violet/60" />
              </span>
            </button>
          ))}
        </div>
      )}
    </PaperCard>
  );
}

/* ---------------- Revision risk ---------------- */

function RevisionRisk({
  onExam,
  onNotes,
  onFlashcards,
}: {
  onExam: () => void;
  onNotes: (t: string) => void;
  onFlashcards: (t: string) => void;
}) {
  const risk = usePyqStore((s) => s.analysis?.revisionRisk ?? []);
  const tone: Record<string, string> = {
    High: "border-danger/40 bg-danger/5",
    Medium: "border-warning/40 bg-warning/5",
    Low: "border-success/40 bg-success/5",
  };
  return (
    <PaperCard className="rounded-2xl border border-border bg-card p-5">
      <h3 className="mb-1 text-sm font-semibold uppercase tracking-wider text-violet/80">
        Revision Risk Dashboard
      </h3>
      <p className="mb-3 text-xs text-muted-foreground">
        High frequency + low accuracy = high risk. Based on topics you've
        practiced.
      </p>
      {risk.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          Take a PYQ mock exam to build per-topic accuracy and surface revision
          priorities.{" "}
          <button className="text-violet hover:underline" onClick={onExam}>
            Generate one →
          </button>
        </p>
      ) : (
        <div className="space-y-2">
          {risk.map((r) => (
            <div
              key={r.topic}
              className={`flex flex-wrap items-center justify-between gap-3 rounded-lg border p-3 ${tone[r.risk]}`}
            >
              <div>
                <div className="font-medium">{r.topic}</div>
                <div className="text-xs text-muted-foreground">
                  Appears {r.occurrences}× · Accuracy {r.accuracy}%
                </div>
              </div>
              <div className="flex items-center gap-2">
                <PaperBadge
                  tone={
                    r.risk === "High"
                      ? "brick"
                      : r.risk === "Medium"
                        ? "ochre"
                        : "sage"
                  }
                >
                  {r.risk} risk
                </PaperBadge>
                <GhostButton size="sm" onClick={() => onNotes(r.topic)}>
                  <NotebookPen className="size-4" /> Revise
                </GhostButton>
                <GhostButton size="sm" onClick={() => onFlashcards(r.topic)}>
                  <Layers className="size-4" /> Cards
                </GhostButton>
              </div>
            </div>
          ))}
        </div>
      )}
    </PaperCard>
  );
}

/* ---------------- Exam readiness ---------------- */

function ExamReadiness({
  a,
}: {
  a: NonNullable<ReturnType<typeof usePyqStore.getState>["analysis"]>;
}) {
  const r = a.readiness;
  const weak = r.weakTopics ?? [];
  const strong = r.strongTopics ?? [];
  return (
    <PaperCard className="rounded-2xl border border-border bg-card p-5">
      <h3 className="mb-3 text-sm font-semibold uppercase tracking-wider text-violet/80">
        Exam Readiness
      </h3>
      <div className="grid gap-4 sm:grid-cols-3">
        <div>
          <div className="font-display text-3xl">{r.readiness ?? 0}%</div>
          <div className="text-xs text-muted-foreground">
            Estimated readiness
          </div>
        </div>
        <div>
          <div className="font-display text-3xl">{r.coverage ?? 0}%</div>
          <div className="text-xs text-muted-foreground">
            Topic coverage (practiced)
          </div>
        </div>
        <div className="text-sm">
          <div className="text-success">{strong.length} strong</div>
          <div className="text-danger">{weak.length} weak</div>
        </div>
      </div>
      {(weak.length > 0 || strong.length > 0) && (
        <div className="mt-4 flex flex-wrap gap-2">
          {strong.map((t) => (
            <PaperBadge key={t} className="border-success/40 text-success">
              {t}
            </PaperBadge>
          ))}
          {weak.map((t) => (
            <PaperBadge key={t} className="border-danger/40 text-danger">
              {t}
            </PaperBadge>
          ))}
        </div>
      )}
      {weak.length === 0 && strong.length === 0 && (
        <p className="mt-3 text-xs text-muted-foreground">
          No practice data yet — readiness is an estimate built from PYQ
          mock-exam results.
        </p>
      )}
    </PaperCard>
  );
}

/* ---------------- Question card (inline edit/delete) ---------------- */

const QTYPES = [
  "definition",
  "explanation",
  "comparison",
  "advantages",
  "architecture",
  "case_study",
  "numerical",
  "problem_solving",
  "short_answer",
  "long_answer",
  "other",
];

function QuestionCard({ q }: { q: PyqQuestion }) {
  const updateQuestion = usePyqStore((s) => s.updateQuestion);
  const deleteQuestion = usePyqStore((s) => s.deleteQuestion);

  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState({ ...q });

  useEffect(() => {
    if (!editing) setDraft({ ...q });
  }, [q]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleSave = async () => {
    try {
      await updateQuestion(q.id, {
        text: draft.text,
        topic: draft.topic,
        subtopics: draft.subtopics,
        difficulty: draft.difficulty,
        type: draft.type,
        marks: draft.marks,
        year: draft.year,
      });
      setEditing(false);
    } catch {
      // error toast already shown by updateQuestion; keep editing open
    }
  };

  const handleDelete = () => {
    if (window.confirm("Remove this question?")) {
      deleteQuestion(q.id);
    }
  };

  if (editing) {
    return (
      <PaperPanel className="rounded-lg border border-border bg-muted/30 p-3 space-y-2">
        <textarea
          className="w-full rounded border border-border bg-background p-2 text-sm resize-none"
          rows={3}
          value={draft.text}
          onChange={(e) => setDraft((d) => ({ ...d, text: e.target.value }))}
        />
        <div className="flex flex-wrap gap-2">
          <input
            className="rounded border border-border bg-background px-2 py-1 text-xs w-36"
            placeholder="Topic"
            value={draft.topic}
            onChange={(e) => setDraft((d) => ({ ...d, topic: e.target.value }))}
          />
          <select
            className="rounded border border-border bg-background px-2 py-1 text-xs"
            value={draft.difficulty}
            onChange={(e) =>
              setDraft((d) => ({ ...d, difficulty: e.target.value }))
            }
          >
            {["Easy", "Medium", "Hard"].map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
          <select
            className="rounded border border-border bg-background px-2 py-1 text-xs"
            value={draft.type}
            onChange={(e) => setDraft((d) => ({ ...d, type: e.target.value }))}
          >
            {QTYPES.map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
          <input
            className="rounded border border-border bg-background px-2 py-1 text-xs w-20"
            type="number"
            placeholder="Marks"
            value={draft.marks ?? ""}
            onChange={(e) =>
              setDraft((d) => ({
                ...d,
                marks: e.target.value ? Number(e.target.value) : null,
              }))
            }
          />
          <input
            className="rounded border border-border bg-background px-2 py-1 text-xs w-20"
            type="number"
            placeholder="Year"
            value={draft.year ?? ""}
            onChange={(e) =>
              setDraft((d) => ({
                ...d,
                year: e.target.value ? Number(e.target.value) : null,
              }))
            }
          />
        </div>
        <div className="flex gap-2">
          <button
            className="flex items-center gap-1 rounded px-2 py-1 text-xs bg-primary text-primary-foreground hover:opacity-90"
            onClick={handleSave}
          >
            <Save className="size-3" /> Save
          </button>
          <button
            className="flex items-center gap-1 rounded px-2 py-1 text-xs border border-border hover:bg-muted"
            onClick={() => {
              setDraft({ ...q });
              setEditing(false);
            }}
          >
            <X className="size-3" /> Cancel
          </button>
        </div>
      </PaperPanel>
    );
  }

  return (
    <PaperPanel className="group rounded-lg border border-border p-3">
      <div className="flex items-start justify-between gap-2">
        <p className="text-sm flex-1">{q.text}</p>
        <div className="flex shrink-0 gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
          <button
            className="rounded p-1 hover:bg-muted text-muted-foreground hover:text-foreground"
            title="Edit question"
            onClick={() => {
              setDraft({ ...q });
              setEditing(true);
            }}
          >
            <Pencil className="size-3.5" />
          </button>
          <button
            className="rounded p-1 hover:bg-muted text-muted-foreground hover:text-danger"
            title="Delete question"
            onClick={handleDelete}
          >
            <Trash2 className="size-3.5" />
          </button>
        </div>
      </div>
      <div className="mt-2 flex flex-wrap gap-1.5 text-xs">
        <PaperBadge>{q.topic}</PaperBadge>
        {q.subtopics?.map((st) => (
          <PaperBadge key={st} className="text-violet">
            {st}
          </PaperBadge>
        ))}
        <PaperBadge className="text-sm">{q.difficulty}</PaperBadge>
        <PaperBadge>{q.type.replace(/_/g, " ")}</PaperBadge>
        {q.marks != null && <PaperBadge>{q.marks} marks</PaperBadge>}
        {q.year != null && <PaperBadge>{q.year}</PaperBadge>}
        {(q.predictedBloom || q.declaredBloom) && (
          <PaperBadge tone="lavender">
            {q.predictedBloom || q.declaredBloom}
          </PaperBadge>
        )}
        {q.declaredCo && (
          <PaperBadge tone="ochre">{q.declaredCo}</PaperBadge>
        )}
        {q.unitId != null && (
          <PaperBadge tone="sky">Unit {q.unitId}</PaperBadge>
        )}
        {q.syllabusStatus === "out_of_syllabus" && (
          <PaperBadge tone="brick">Out of Syllabus</PaperBadge>
        )}
      </div>
    </PaperPanel>
  );
}

/* ---------------- Question explorer ---------------- */

function QuestionExplorer() {
  const questions = usePyqStore((s) => s.questions);
  const analysis = usePyqStore((s) => s.analysis);
  const filters = usePyqStore((s) => s.filters);
  const setFilter = usePyqStore((s) => s.setFilter);
  const fetchQuestions = usePyqStore((s) => s.fetchQuestions);

  const topics = analysis?.topicFrequency.map((t) => t.topic) ?? [];
  const years = useMemo(
    () =>
      [
        ...new Set(
          questions.map((q) => q.year).filter((y): y is number => y != null),
        ),
      ].sort((a, b) => b - a),
    [questions],
  );

  // Re-fetch when structured filters change (search is debounced separately below).
  useEffect(() => {
    fetchQuestions();
  }, [filters.year, filters.topic, filters.difficulty, filters.type]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <PaperCard className="rounded-2xl border border-border bg-card p-5">
      <h3 className="mb-3 text-sm font-semibold uppercase tracking-wider text-violet/80">
        Question Explorer
      </h3>
      <div className="mb-4 flex flex-wrap gap-2">
        <div className="relative min-w-[200px] flex-1">
          <Search className="absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <PaperInput
            placeholder="Search questions…"
            className="pl-8"
            value={filters.q ?? ""}
            onChange={(e) => {
              setFilter("q", e.target.value);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") fetchQuestions();
            }}
            icon={<Search />}
          />
        </div>
        <FilterSelect
          label="Topic"
          value={filters.topic}
          options={topics}
          onChange={(v) => setFilter("topic", v)}
        />
        <FilterSelect
          label="Difficulty"
          value={filters.difficulty}
          options={["Easy", "Medium", "Hard"]}
          onChange={(v) => setFilter("difficulty", v)}
        />
        <FilterSelect
          label="Type"
          value={filters.type}
          options={[
            "definition",
            "explanation",
            "comparison",
            "advantages",
            "architecture",
            "case_study",
            "numerical",
            "problem_solving",
            "short_answer",
            "long_answer",
            "other",
          ]}
          onChange={(v) => setFilter("type", v)}
        />
        <FilterSelect
          label="Year"
          value={filters.year != null ? String(filters.year) : undefined}
          options={years.map(String)}
          onChange={(v) => setFilter("year", v ? Number(v) : undefined)}
        />
      </div>
      <div className="max-h-[460px] space-y-2 overflow-y-auto">
        {questions.length === 0 && (
          <p className="text-sm text-muted-foreground">
            No questions match these filters.
          </p>
        )}
        {questions.map((q) => (
          <QuestionCard key={q.id} q={q} />
        ))}
      </div>
    </PaperCard>
  );
}

function FilterSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string | undefined;
  options: string[];
  onChange: (v: string | undefined) => void;
}) {
  const opts = [
    { value: "", label: `All ${label.toLowerCase()}` },
    ...options.map((o) => ({ value: o, label: o })),
  ];
  return (
    <div className="w-32">
      <PaperSelect
        value={value ?? ""}
        onChange={(v) => onChange(v === "" ? undefined : v)}
        options={opts}
        placeholder={label}
      />
    </div>
  );
}

/* ---------------- Paper list ---------------- */

function PaperList({
  papers,
  onAuditDone,
}: {
  papers: ReturnType<typeof usePyqStore.getState>["papers"];
  onAuditDone?: () => void;
}) {
  const deletePaper = usePyqStore((s) => s.deletePaper);
  const [auditingId, setAuditingId] = useState<number | null>(null);
  const [auditResults, setAuditResults] = useState<Record<number, PaperAuditResult>>({});

  if (papers.length === 0) return null;

  const handleAudit = async (paperId: number) => {
    setAuditingId(paperId);
    try {
      const res = await api.auditPyqPaper(paperId);
      setAuditResults((prev) => ({ ...prev, [paperId]: res }));
      const crit = Number(res.summary?.critical_count ?? 0);
      const warn = Number(res.summary?.warning_count ?? 0);
      if (crit > 0) {
        toast.warning(`Audit complete: ${crit} critical, ${warn} warnings`);
      } else {
        toast.success(`Audit complete: ${res.findings.length} findings`);
      }
      onAuditDone?.();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Failed to audit paper");
    } finally {
      setAuditingId(null);
    }
  };

  const criticalEntries = Object.entries(auditResults).filter(
    ([, res]) => Number(res.summary?.critical_count ?? 0) > 0,
  );

  return (
    <PaperCard className="rounded-2xl border border-border bg-card p-5 space-y-3">
      <h3 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">
        Analyzed Papers
      </h3>

      {criticalEntries.length > 0 && (
        <div className="rounded-xl border border-danger/40 bg-danger/10 px-4 py-3 text-sm text-danger flex items-start gap-2.5">
          <AlertTriangle className="size-4 shrink-0 mt-0.5" />
          <div>
            <div className="font-semibold">Critical OR-CO / Syllabus Coverage Alert</div>
            <p className="text-xs opacity-90">
              {criticalEntries.length} audited paper{criticalEntries.length > 1 ? "s have" : " has"} critical OR-pair CO mismatches or out-of-syllabus issues.
            </p>
          </div>
        </div>
      )}

      <div className="space-y-2">
        {papers.map((p) => {
          const audit = auditResults[p.id];
          const isAuditing = auditingId === p.id;
          return (
            <PaperPanel
              key={p.id}
              className="rounded-lg border border-border"
            >
              <div className="flex items-center justify-between p-3 gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  <FileText className="size-4 shrink-0 text-muted-foreground" />
                  <div className="min-w-0">
                    <div className="truncate text-sm font-medium">
                      {p.title}
                    </div>
                    <div className="text-xs text-muted-foreground">
                      {p.year ? `${p.year} · ` : ""}
                      {p.questionCount} questions · {p.createdAt}
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  {audit && (
                    <PaperBadge
                      tone={Number(audit.summary?.critical_count ?? 0) > 0 ? "brick" : "sage"}
                    >
                      {audit.findings.length} findings
                    </PaperBadge>
                  )}
                  <GhostButton
                    size="sm"
                    onClick={() => handleAudit(p.id)}
                    disabled={isAuditing}
                  >
                    {isAuditing ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <ShieldCheck className="size-3.5" />
                    )}
                    {isAuditing ? "Auditing…" : "Audit"}
                  </GhostButton>
                  <GhostButton
                    size="sm"
                    onClick={() => deletePaper(p.id)}
                  >
                    <Trash2 className="size-4" />
                  </GhostButton>
                </div>
              </div>
              {audit && audit.findings.length > 0 && (
                <div className="border-t border-border/60 bg-paper-panel/40 px-3 py-2 space-y-1">
                  {audit.findings.slice(0, 5).map((f, idx) => (
                    <div key={idx} className="text-xs flex items-start gap-2">
                      <span
                        className={`font-semibold uppercase ${
                          f.severity === "critical" ? "text-danger" : "text-warning"
                        }`}
                      >
                        [{f.severity ?? "info"}]
                      </span>
                      <span className="text-ink-muted">{f.message}</span>
                    </div>
                  ))}
                  {audit.findings.length > 5 && (
                    <div className="text-[11px] text-ink-muted">
                      +{audit.findings.length - 5} more findings
                    </div>
                  )}
                </div>
              )}
            </PaperPanel>
          );
        })}
      </div>
    </PaperCard>
  );
}

/* ---------------- Syllabus & CO Coverage Tab ---------------- */

function SyllabusCoCoverageTab({ analysis }: { analysis: PyqAnalysisData }) {
  const units = analysis.unitCoverage ?? [];
  const cos = analysis.coCoverage ?? [];
  const maxUnitQ = Math.max(1, ...units.map((u) => u.questions));
  const maxCoQ = Math.max(1, ...cos.map((c) => c.questions));

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <PaperCard className="rounded-2xl border border-border bg-card p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-violet/80">
            Syllabus Unit Coverage
          </h3>
          <PaperBadge tone="ink">{units.length} units</PaperBadge>
        </div>
        {units.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No syllabus units uploaded for this course yet. Upload a syllabus in the course&apos;s Syllabus &amp; COs tab.
          </p>
        ) : (
          <div className="space-y-3">
            {units.map((u) => {
              const zero = u.questions === 0;
              const pct = Math.round((u.questions / maxUnitQ) * 100);
              return (
                <div
                  key={u.unitNumber}
                  className={`rounded-lg border p-3 ${
                    zero ? "border-warning/60 bg-warning/5" : "border-border"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 text-sm">
                    <span className="font-medium truncate">
                      Unit {u.unitNumber}: {u.title}
                    </span>
                    <PaperBadge tone={zero ? "ochre" : "sage"}>
                      {u.questions} {u.questions === 1 ? "question" : "questions"}
                    </PaperBadge>
                  </div>
                  <div className="mt-2">
                    <SketchProgress
                      value={zero ? 0 : Math.max(6, pct)}
                      height={14}
                      color={zero ? "#b07a2e" : "#4f4d7a"}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </PaperCard>

      <PaperCard className="rounded-2xl border border-border bg-card p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-violet/80">
            Course Outcome (CO) Coverage
          </h3>
          <PaperBadge tone="ink">{cos.length} COs</PaperBadge>
        </div>
        {cos.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No course outcomes defined yet. Add them in the course&apos;s Syllabus &amp; COs tab.
          </p>
        ) : (
          <div className="space-y-3">
            {cos.map((co) => {
              const pct = Math.round((co.questions / maxCoQ) * 100);
              return (
                <div key={co.code} className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2 text-sm">
                    <div className="min-w-0">
                      <span className="font-semibold text-ink">{co.code}</span>
                      {co.description && (
                        <span className="ml-2 text-xs text-muted-foreground truncate">
                          {co.description}
                        </span>
                      )}
                    </div>
                    <span className="shrink-0 text-xs font-medium text-ink-muted">
                      {co.questions} Qs
                    </span>
                  </div>
                  <SketchProgress
                    value={co.questions === 0 ? 0 : Math.max(6, pct)}
                    height={14}
                    color="#3f7a4e"
                  />
                </div>
              );
            })}
          </div>
        )}
      </PaperCard>
    </div>
  );
}

/* ---------------- Bloom & Repeats Tab ---------------- */

function BloomAndRepeatsTab({ analysis }: { analysis: PyqAnalysisData }) {
  const bloom = analysis.bloomDistribution ?? [];
  const clusters = analysis.repeatClusters ?? [];
  const maxBloom = Math.max(1, ...bloom.map((b) => b.count));
  const [openCluster, setOpenCluster] = useState<number | null>(0);

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <PaperCard className="rounded-2xl border border-border bg-card p-5 space-y-4">
        <h3 className="text-sm font-semibold uppercase tracking-wider text-violet/80">
          Bloom&apos;s Taxonomy Distribution (BL1–BL6)
        </h3>
        {bloom.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Run an Audit on a paper to classify questions across BL1–BL6.
          </p>
        ) : (
          <div className="space-y-3">
            {bloom.map((b) => {
              const pct = Math.round((b.count / maxBloom) * 100);
              return (
                <div key={b.level} className="flex items-center gap-3 text-sm">
                  <span className="w-10 font-architect font-semibold text-ink">
                    {b.level}
                  </span>
                  <div className="flex-1">
                    <SketchProgress
                      value={b.count === 0 ? 0 : Math.max(5, pct)}
                      height={14}
                      color="#4f4d7a"
                    />
                  </div>
                  <span className="w-10 text-right text-xs text-muted-foreground">
                    {b.count}
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </PaperCard>

      <PaperCard className="rounded-2xl border border-border bg-card p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-violet/80">
            Repeated Question Clusters
          </h3>
          <PaperBadge tone="ink">{clusters.length} clusters</PaperBadge>
        </div>
        {clusters.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No repeated question clusters detected yet.
          </p>
        ) : (
          <div className="space-y-2">
            {clusters.map((c, idx) => {
              const isOpen = openCluster === idx;
              return (
                <PaperPanel key={idx} className="rounded-lg border border-border overflow-hidden">
                  <GhostButton
                    type="button"
                    onClick={() => setOpenCluster(isOpen ? null : idx)}
                    className="flex h-auto w-full items-center justify-between gap-2 px-3 py-2.5 text-left"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      {isOpen ? (
                        <ChevronDown className="size-4 shrink-0 text-ink-muted" />
                      ) : (
                        <ChevronRight className="size-4 shrink-0 text-ink-muted" />
                      )}
                      <Repeat className="size-3.5 shrink-0 text-violet" />
                      <span className="text-sm font-medium truncate">
                        Asked {c.count} times
                      </span>
                    </div>
                    <div className="flex flex-wrap gap-1 shrink-0">
                      {c.years.map((y) => (
                        <Pill key={y} tone="ink">
                          {y}
                        </Pill>
                      ))}
                    </div>
                  </GhostButton>
                  {isOpen && (
                    <div className="border-t border-border/60 bg-paper-panel/40 px-3 py-2.5 text-xs text-ink-muted">
                      {c.representative}
                    </div>
                  )}
                </PaperPanel>
              );
            })}
          </div>
        )}
      </PaperCard>
    </div>
  );
}

/* ---------------- Topic detail drawer ---------------- */

function TopicDrawer({
  onQuiz,
  onNotes,
  onFlashcards,
  onExam,
}: {
  onQuiz: (t: string) => void;
  onNotes: (t: string) => void;
  onFlashcards: (t: string) => void;
  onExam: () => void;
}) {
  const topic = usePyqStore((s) => s.selectedTopic);
  const analysis = usePyqStore((s) => s.analysis);
  const setField = usePyqStore((s) => s.setField);
  const row = analysis?.topicFrequency.find((t) => t.topic === topic);
  const trend = analysis?.yearTrends.find((t) => t.topic === topic);
  return (
    <PaperDrawer
      open={!!topic}
      onClose={() => setField("selectedTopic", null)}
      title={topic ?? undefined}
      side="right"
      width={480}
    >
      {row && (
        <div className="space-y-4 text-sm">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <span className="text-muted-foreground">Frequency:</span>{" "}
              {row.frequency}
            </div>
            <div>
              <span className="text-muted-foreground">Occurrences:</span>{" "}
              {row.occurrences}
            </div>
            <div className="flex items-center gap-1">
              <span className="text-muted-foreground">Trend:</span>{" "}
              <TrendIcon trend={row.trend} /> {row.trend}
            </div>
            <div className="flex items-center gap-1">
              <span className="text-muted-foreground">Importance:</span>{" "}
              <Stars n={row.importance} />
            </div>
          </div>
          <div>
            <span className="text-muted-foreground">Your performance: </span>
            <Accuracy value={row.accuracy} />
          </div>
          {row.subtopics.length > 0 && (
            <div>
              <p className="mb-1 text-xs font-medium text-muted-foreground">
                Subtopics / related concepts
              </p>
              <div className="flex flex-wrap gap-1.5">
                {row.subtopics.map((s) => (
                  <PaperBadge key={s} className="text-violet">
                    {s}
                  </PaperBadge>
                ))}
              </div>
            </div>
          )}
          {row.styles.length > 0 && (
            <div>
              <p className="mb-1 text-xs font-medium text-muted-foreground">
                Common question styles
              </p>
              <div className="flex flex-wrap gap-1.5">
                {row.styles.map((s) => (
                  <PaperBadge key={s}>{s.replace(/_/g, " ")}</PaperBadge>
                ))}
              </div>
            </div>
          )}
          {trend && <YearTimeline trends={[trend]} />}
          <div className="flex flex-wrap gap-2 pt-1">
            <GhostButton size="sm" onClick={() => onNotes(row.topic)}>
              <NotebookPen className="size-4" /> Notes
            </GhostButton>
            <GhostButton size="sm" onClick={() => onFlashcards(row.topic)}>
              <Layers className="size-4" /> Flashcards
            </GhostButton>
            <GhostButton size="sm" onClick={() => onQuiz(row.topic)}>
              <ListChecks className="size-4" /> Quiz
            </GhostButton>
            <PaperButton size="sm" onClick={onExam}>
              <GraduationCap className="size-4" /> Mock Exam
            </PaperButton>
          </div>
        </div>
      )}
    </PaperDrawer>
  );
}
