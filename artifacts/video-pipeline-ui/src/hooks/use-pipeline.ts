import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";

export type StageStatus = "idle" | "running" | "done" | "warning" | "error";

export interface PipelineStage {
  stage: number;
  label: string;
  status: StageStatus;
  error: string | null;
  warning?: string | null;
  progress?: number | null;
  progress_message?: string | null;
}

export interface PipelineStatus {
  running: boolean;
  stages: PipelineStage[];
}

export interface QcReport {
  available: boolean;
  report_text?: string;
  video_available?: boolean;
  video_filename?: string;
}

export function useScript() {
  return useQuery({
    queryKey: ["pipeline", "script"],
    queryFn: async () => {
      const res = await fetch("/api/pipeline/script");
      if (!res.ok) throw new Error("Failed to fetch script");
      return res.json() as Promise<{ text: string }>;
    },
  });
}

export function usePipelineStatus() {
  return useQuery({
    queryKey: ["pipeline", "status"],
    queryFn: async () => {
      const res = await fetch("/api/pipeline/status");
      if (!res.ok) throw new Error("Failed to fetch status");
      return res.json() as Promise<PipelineStatus>;
    },
    refetchInterval: 2000,
  });
}

export function useRunPipeline() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ text, imagePromptsText }: { text: string; imagePromptsText?: string }) => {
      const res = await fetch("/api/pipeline/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, image_prompts_text: imagePromptsText }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.error || "Failed to start pipeline");
      }
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["pipeline", "status"] });
      queryClient.invalidateQueries({ queryKey: ["image-gen", "status"] });
      queryClient.invalidateQueries({ queryKey: ["image-gen", "prompts"] });
    },
  });
}

// Signals a stop to a running pipeline — the process itself keeps running
// until the current stage (and, for stage 7, in-flight image requests)
// finishes; nothing new is started after that.
export function useStopPipeline() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const res = await fetch("/api/pipeline/stop", { method: "POST" });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.error || "Failed to stop pipeline");
      }
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["pipeline", "status"] });
    },
  });
}

// ---------------------------------------------------------------------------
// Secrets / API-key management
// ---------------------------------------------------------------------------

export type SecretSource = "local" | "env" | "none";

export interface SecretKeyStatus {
  set: boolean;
  source: SecretSource;
}

export interface SecretsStatus {
  keys: Record<string, SecretKeyStatus>;
}

export function useSecretsStatus() {
  return useQuery({
    queryKey: ["secrets", "status"],
    queryFn: async () => {
      const res = await fetch("/api/secrets/status");
      if (!res.ok) throw new Error("Failed to fetch secrets status");
      return res.json() as Promise<SecretsStatus>;
    },
    staleTime: 5000,
  });
}

export function useSaveSecrets() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, string>) => {
      const res = await fetch("/api/secrets", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.error || "Failed to save secrets");
      }
      return res.json() as Promise<SecretsStatus & { ok: boolean }>;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["secrets", "status"] });
    },
  });
}

export function useRunFromStage() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (from_stage: number) => {
      const res = await fetch("/api/pipeline/run-from", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ from_stage }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.error || "Failed to restart from stage");
      }
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["pipeline", "status"] });
    },
  });
}

export function useResetPipeline() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const res = await fetch("/api/pipeline/reset", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirm: true }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.error || "Failed to reset pipeline");
      }
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["pipeline", "status"] });
      queryClient.invalidateQueries({ queryKey: ["pipeline", "qc"] });
    },
  });
}

export function useQcReport(enabled: boolean) {
  return useQuery({
    queryKey: ["pipeline", "qc"],
    queryFn: async () => {
      const res = await fetch("/api/pipeline/qc");
      if (!res.ok) throw new Error("Failed to fetch QC report");
      return res.json() as Promise<QcReport>;
    },
    enabled,
  });
}
