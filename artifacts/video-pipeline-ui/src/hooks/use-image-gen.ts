import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";

// ---------------------------------------------------------------------------
// Style references ("Референсы стиля") — 3 fixed slots uploaded once and
// reused for every image generation batch.
// ---------------------------------------------------------------------------

export const REFERENCE_SLOTS = [
  { slot: "master_scene", label: "Референс 1" },
  { slot: "character", label: "Референс 2" },
  { slot: "typography", label: "Референс 3" },
] as const;

export type ReferenceSlot = (typeof REFERENCE_SLOTS)[number]["slot"];

export interface ReferenceRecord {
  url: string;
  objectPath: string;
  originalName: string;
  uploadedAt: string;
}

export function useReferences() {
  return useQuery({
    queryKey: ["references"],
    queryFn: async () => {
      const res = await fetch("/api/references");
      if (!res.ok) throw new Error("Failed to fetch references");
      return res.json() as Promise<{ references: Partial<Record<ReferenceSlot, ReferenceRecord>> }>;
    },
  });
}

export function useUploadReference() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ slot, file }: { slot: ReferenceSlot; file: File }) => {
      const formData = new FormData();
      formData.append("file", file);
      const res = await fetch(`/api/references/${slot}`, { method: "POST", body: formData });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.error || "Failed to upload reference");
      }
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["references"] });
    },
  });
}

export function useDeleteReference() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (slot: ReferenceSlot) => {
      const res = await fetch(`/api/references/${slot}`, { method: "DELETE" });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.error || "Failed to delete reference");
      }
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["references"] });
    },
  });
}

// ---------------------------------------------------------------------------
// Stage 7 — image generation via Atlas Cloud ("Генерация картинок")
// ---------------------------------------------------------------------------

export type ImageGenEntryStatus = "pending" | "processing" | "completed" | "failed";

export interface ImageGenEntry {
  index: number;
  prompt_text: string;
  status: ImageGenEntryStatus;
  prediction_id: string | null;
  output_url: string | null;
  local_path: string | null;
  attempts: number;
  cost: number;
  created_at: number | null;
  completed_at: number | null;
  error: string | null;
}

export interface ImageGenSummary {
  total: number;
  completed: number;
  failed: number;
  processing: number;
  pending: number;
  total_cost_usd: number;
}

export interface ImageGenStatus {
  running: boolean;
  summary: ImageGenSummary | null;
  entries: ImageGenEntry[];
  error: string | null;
}

export function useImageGenStatus() {
  return useQuery({
    queryKey: ["image-gen", "status"],
    queryFn: async () => {
      const res = await fetch("/api/image-gen/status");
      if (!res.ok) throw new Error("Failed to fetch image generation status");
      return res.json() as Promise<ImageGenStatus>;
    },
    refetchInterval: 2500,
  });
}

export function usePrompts() {
  return useQuery({
    queryKey: ["image-gen", "prompts"],
    queryFn: async () => {
      const res = await fetch("/api/image-gen/prompts");
      if (!res.ok) throw new Error("Failed to fetch prompts");
      return res.json() as Promise<{ text: string }>;
    },
  });
}

// ---------------------------------------------------------------------------
// Master-style prompt — one text block prepended to every scene prompt before
// sending to Atlas Cloud: [master-prompt]\n\n[scene-prompt]
// ---------------------------------------------------------------------------

export function useMasterPrompt() {
  return useQuery({
    queryKey: ["image-gen", "master-prompt"],
    queryFn: async () => {
      const res = await fetch("/api/image-gen/master-prompt");
      if (!res.ok) throw new Error("Failed to fetch master prompt");
      return res.json() as Promise<{ text: string }>;
    },
  });
}

export function useSaveMasterPrompt() {
  return useMutation({
    mutationFn: async (text: string) => {
      const res = await fetch("/api/image-gen/master-prompt", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      if (!res.ok) throw new Error("Failed to save master prompt");
      return res.json();
    },
  });
}

// ---------------------------------------------------------------------------
// Retry — resets a failed/pending entry to "pending" and triggers a background
// orchestrator run for just that entry (resumability skips completed ones).
// ---------------------------------------------------------------------------

export function useRetryImageGen() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (index: number) => {
      const res = await fetch(`/api/image-gen/retry/${index}`, { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data.ok === false) throw new Error(data.error || "Retry failed");
      return data as { ok: boolean; message?: string };
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["image-gen"] });
    },
  });
}

// Image generation (stage 7) is started only through the unified "Run
// Pipeline" flow now (see useRunPipeline / useRunFromStage in use-pipeline.ts)
// — there is no standalone start/stop mutation here anymore.
