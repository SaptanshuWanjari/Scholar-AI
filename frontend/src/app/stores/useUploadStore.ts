import { create } from "zustand";
import { toast } from "@/app/lib/toast";
import { useNotificationStore } from "./useNotificationStore";
import { emitDataChanged } from "@/app/lib/dataEvents";

export interface UploadQueueItem {
  id: string;
  fileName: string;
  status: "queued" | "uploading" | "processing" | "completed" | "failed";
  error?: string;
}

interface UploadStoreState {
  uploads: UploadQueueItem[];
  enqueue: (
    files: FileList | File[],
    onUploadFile: (file: File) => Promise<void>,
    onBatchComplete?: (result: { completed: number; failed: number }) => void,
    concurrency?: number,
  ) => Promise<void>;
  clearCompleted: () => void;
}

export const useUploadStore = create<UploadStoreState>((set) => ({
  uploads: [],

  enqueue: async (files, onUploadFile, onBatchComplete, concurrency = 3) => {
    const fileArr = Array.from(files);
    const items: UploadQueueItem[] = fileArr.map((f) => ({
      id: `up-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      fileName: f.name,
      status: "queued",
    }));
    set((s) => ({ uploads: [...s.uploads, ...items] }));

    let completed = 0;
    let failed = 0;

    const processOne = async (item: UploadQueueItem, file: File) => {
      set((s) => ({
        uploads: s.uploads.map((u) =>
          u.id === item.id ? { ...u, status: "uploading" } : u,
        ),
      }));
      try {
        await onUploadFile(file);
        set((s) => ({
          uploads: s.uploads.map((u) =>
            u.id === item.id ? { ...u, status: "completed" } : u,
          ),
        }));
        completed++;
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Upload failed";
        set((s) => ({
          uploads: s.uploads.map((u) =>
            u.id === item.id ? { ...u, status: "failed", error: msg } : u,
          ),
        }));
        failed++;
        useNotificationStore.getState().add({
          title: `Upload failed: ${item.fileName}`,
          status: "error",
          message: msg,
        });
      }
    };

    const running = new Set<Promise<void>>();
    for (let i = 0; i < items.length; i++) {
      const p = processOne(items[i], fileArr[i]).finally(() => running.delete(p));
      running.add(p);
      if (running.size >= concurrency) {
        await Promise.race(running);
      }
    }
    await Promise.allSettled(running);

    if (completed > 0) {
      useNotificationStore.getState().add({
        title: `${completed} document${completed > 1 ? "s" : ""} indexed`,
        status: "success",
      });
      emitDataChanged("documents", "courses", "syllabus", "knowledge");
    }
    if (onBatchComplete) {
      onBatchComplete({ completed, failed });
    } else if (completed > 0) {
      toast.success(`${completed} document${completed > 1 ? "s" : ""} indexed`);
    }
  },

  clearCompleted: () =>
    set((s) => ({
      uploads: s.uploads.filter(
        (u) => u.status === "queued" || u.status === "uploading" || u.status === "processing",
      ),
    })),
}));
