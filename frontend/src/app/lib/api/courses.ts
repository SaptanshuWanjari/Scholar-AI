import type { Course, CourseStats, ArtifactItem } from "../types";
import { request, json, BASE } from "./client";
import type { PackageMeta } from "./teach";

export interface ArtifactRecommendation {
  artifact: "notes" | "flashcards" | "quiz" | "mindmap" | "diagram" | "difference";
  stars: number;
  reason: string;
}

export interface SyllabusUnit {
  id: number;
  course: string;
  unitNumber: number;
  title: string;
  summary: string;
  topics: string[];
}

export interface CourseOutcomeInput {
  code: string;
  description: string;
  targetBloom?: string | null;
}

export interface CourseOutcome extends CourseOutcomeInput {
  id: number;
  course: string;
}

export interface SyllabusUploadResult {
  course: string;
  filename: string;
  units: number;
  outcomes: number;
}

export const coursesApi = {
  listCourses(): Promise<Course[]> {
    return request<Course[]>("/api/courses");
  },
  createCourse(name: string, systemPrompt?: string): Promise<Course> {
    return request<Course>("/api/courses", json({ name, systemPrompt }));
  },
  updateCourse(id: string, name: string, systemPrompt?: string): Promise<Course> {
    return request<Course>(`/api/courses/${id}`, { ...json({ name, systemPrompt }), method: "PUT" });
  },
  deleteCourse(id: string): Promise<void> {
    return request<void>(`/api/courses/${id}`, { method: "DELETE" });
  },
  getCourseStats(id: string): Promise<CourseStats> {
    return request<CourseStats>(`/api/courses/${id}/stats`);
  },
  getCourseArtifacts(id: string, type?: string): Promise<ArtifactItem[]> {
    const p = new URLSearchParams();
    if (type) p.set("type", type);
    const qs = p.toString();
    return request<ArtifactItem[]>(`/api/courses/${id}/artifacts${qs ? `?${qs}` : ""}`);
  },
  reindexCourse(id: string, idempotencyKey?: string): Promise<{ id: string; kind: string; status: string; label: string }> {
    const headers: Record<string, string> | undefined = idempotencyKey
      ? { "Idempotency-Key": idempotencyKey }
      : undefined;
    return request(`/api/courses/${id}/reindex`, { method: "POST", headers });
  },
  generateCoursePackage(id: string): Promise<PackageMeta> {
    return request<PackageMeta>(`/api/courses/${id}/package`, { method: "POST" });
  },
  exportCourse(id: string): Promise<Blob> {
    return fetch(`${BASE}/api/export/course/${id}`).then((res) => {
      if (!res.ok) throw new Error("Export failed");
      return res.blob();
    });
  },

  // ---- Artifact Recommendations ----
  recommendArtifacts(topic: string): Promise<ArtifactRecommendation[]> {
    return request<{ recommendations: ArtifactRecommendation[] }>("/api/artifacts/recommend", json({ topic }))
      .then((r) => r.recommendations);
  },

  // ---- Syllabus & Course Outcomes ----
  uploadCourseSyllabus(course: string, file: File): Promise<SyllabusUploadResult> {
    const fd = new FormData();
    fd.append("file", file);
    return request<SyllabusUploadResult>(
      `/api/courses/${encodeURIComponent(course)}/syllabus/upload`,
      { method: "POST", body: fd },
    );
  },
  getSyllabusUnits(course: string): Promise<SyllabusUnit[]> {
    return request<SyllabusUnit[]>(`/api/courses/${encodeURIComponent(course)}/syllabus`);
  },
  getCourseOutcomes(course: string): Promise<CourseOutcome[]> {
    return request<CourseOutcome[]>(`/api/courses/${encodeURIComponent(course)}/outcomes`);
  },
  putCourseOutcomes(course: string, outcomes: CourseOutcomeInput[]): Promise<CourseOutcome[]> {
    return request<CourseOutcome[]>(
      `/api/courses/${encodeURIComponent(course)}/outcomes`,
      { ...json(outcomes), method: "PUT" },
    );
  },
};
