import { useRef, useState } from "react";
import { Upload, Loader2, CheckCircle2, XCircle, X } from "lucide-react";
import { motion } from "motion/react";
import { PaperCard, PaperIconCircle, PaperPanel } from "@paper-ui/core";
import { PaperButton, GhostButton, ChipButton } from "@paper-ui/components/buttons";
import { useUploadStore } from "../stores/useUploadStore";
import type { DocumentType } from "../lib/api";

const DOC_TYPE_OPTIONS: { value: DocumentType; label: string }[] = [
  { value: "study_material", label: "Study Material" },
  { value: "syllabus", label: "Syllabus" },
  { value: "course_outcomes", label: "Course Outcomes" },
];

interface UploadZoneProps {
  onUploadFile: (file: File, docType?: DocumentType) => Promise<void>;
  onBatchComplete?: (result: { completed: number; failed: number }) => void;
  accept?: string;
  multiple?: boolean;
  disabled?: boolean;
  label?: string;
  description?: string;
  concurrency?: number;
  showDocTypeSelector?: boolean;
  defaultDocType?: DocumentType;
}

const uploadMeta: Record<string, { icon: typeof Loader2; cls: string }> = {
  queued: { icon: Loader2, cls: "text-muted-foreground" },
  uploading: { icon: Loader2, cls: "text-primary" },
  processing: { icon: Loader2, cls: "text-warning" },
  completed: { icon: CheckCircle2, cls: "text-success" },
  failed: { icon: XCircle, cls: "text-danger" },
};

export function UploadZone({
  onUploadFile,
  onBatchComplete,
  accept = ".pdf,.md,.markdown,.txt",
  multiple = true,
  disabled = false,
  label = "Drop files to upload",
  description = "PDF, Markdown or plain text",
  concurrency = 3,
  showDocTypeSelector = true,
  defaultDocType = "study_material",
}: UploadZoneProps) {
  const [docType, setDocType] = useState<DocumentType>(defaultDocType);
  const uploads = useUploadStore((s) => s.uploads);
  const enqueueStore = useUploadStore((s) => s.enqueue);
  const clearCompleted = useUploadStore((s) => s.clearCompleted);
  const fileInput = useRef<HTMLInputElement>(null);

  const enqueue = (files: FileList | File[]) =>
    enqueueStore(files, (f) => onUploadFile(f, docType), onBatchComplete, concurrency);

  const busy = uploads.some(
    (u) => u.status === "queued" || u.status === "uploading" || u.status === "processing",
  );
  const done = uploads.filter((u) => u.status === "completed").length;
  const total = uploads.length;

  return (
    <>
      <input
        ref={fileInput}
        type="file"
        multiple={multiple}
        accept={accept}
        className="hidden"
        onChange={(e) => {
          const files = e.target.files;
          if (files && files.length > 0) {
            void enqueue(files);
          }
          if (fileInput.current) fileInput.current.value = "";
        }}
      />

      <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}>
        <PaperCard
          className="p-8 text-center cursor-pointer"
          onDragOver={(e: React.DragEvent) => e.preventDefault()}
          onDrop={(e: React.DragEvent) => {
            e.preventDefault();
            if (disabled) return;
            const files = e.dataTransfer.files;
            if (files && files.length > 0) {
              void enqueue(multiple ? files : [files[0]]);
            }
          }}
        >
          {uploads.length === 0 ? (
            <>
              <PaperIconCircle className="p-5 mx-auto flex size-12 items-center justify-center rounded-xl bg-violet-soft text-primary">
                <Upload className="size-6" />
              </PaperIconCircle>
              <h3 className="mt-4 font-caveat text-[26px] text-ink">{label}</h3>
              <p className="mt-1 font-kalam text-sm text-ink-muted">{description}</p>
              {showDocTypeSelector && (
                <div
                  className="mt-3 inline-flex items-center gap-2"
                  onClick={(e: React.MouseEvent) => e.stopPropagation()}
                >
                  {DOC_TYPE_OPTIONS.map((opt) => (
                    <ChipButton
                      key={opt.value}
                      type="button"
                      selected={docType === opt.value}
                      tone={docType === opt.value ? "green" : "paper"}
                      onClick={() => setDocType(opt.value)}
                      className="h-7 px-3 text-xs"
                    >
                      {opt.label}
                    </ChipButton>
                  ))}
                </div>
              )}
              <div>
                <PaperButton
                  tone="dark"
                  className="mt-4 gap-2"
                  onClick={() => fileInput.current?.click()}
                  disabled={disabled}
                >
                  <Upload className="size-4" />
                  Browse files
                </PaperButton>
              </div>
            </>
          ) : (
            <div className="space-y-3 text-left">
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                  <h3 className="font-architect text-sm text-ink">
                    {busy ? "Uploading…" : `${done}/${total} files`}
                  </h3>
                  <span className="font-kalam text-xs text-ink-muted">
                    {done}/{total}
                  </span>
                </div>
                {!busy && (
                  <GhostButton size="sm" onClick={() => clearCompleted()} className="h-7 gap-1 text-xs">
                    <X className="size-3" />
                    Clear
                  </GhostButton>
                )}
              </div>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-black/[0.06]">
                <motion.div
                  className="h-full rounded-full bg-ink"
                  initial={{ width: 0 }}
                  animate={{ width: `${(done / Math.max(total, 1)) * 100}%` }}
                  transition={{ duration: 0.3 }}
                />
              </div>
              <div className="max-h-40 space-y-1 overflow-y-auto">
                {uploads.map((item) => {
                  const m = uploadMeta[item.status];
                  const Icon = m.icon;
                  return (
                    <div key={item.id} className="flex items-center gap-2">
                      <Icon
                        className={`size-3.5 shrink-0 ${
                          item.status === "queued" ||
                          item.status === "uploading" ||
                          item.status === "processing"
                            ? "animate-spin"
                            : ""
                        } ${m.cls}`}
                      />
                      <span className="min-w-0 flex-1 truncate font-kalam text-[14px] text-ink">
                        {item.fileName}
                      </span>
                      {item.status === "failed" && (
                        <span className="truncate font-kalam text-xs text-danger">{item.error}</span>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </PaperCard>
      </motion.div>
    </>
  );
}
