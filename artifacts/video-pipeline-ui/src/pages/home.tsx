import { useState, useEffect, useRef } from "react";
import {
  useScript, usePipelineStatus, useRunPipeline, useRunFromStage,
  useResetPipeline, useQcReport, useSecretsStatus, useSaveSecrets,
  type PipelineStage,
} from "@/hooks/use-pipeline";
import {
  REFERENCE_SLOTS, useReferences, useUploadReference, useDeleteReference,
  useImageGenStatus, usePrompts, useMasterPrompt, useSaveMasterPrompt, useRetryImageGen,
  type ReferenceSlot, type ImageGenEntry,
} from "@/hooks/use-image-gen";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader, CardTitle, CardContent, CardFooter } from "@/components/ui/card";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import {
  Play, RotateCcw, Download, CheckCircle2, Circle, Loader2, XCircle,
  AlertCircle, RefreshCw, KeyRound, Activity, Eye, EyeOff, Save, TriangleAlert,
  ImagePlus, Images, Upload, DollarSign, Trash2,
} from "lucide-react";
import { toast } from "sonner";

// ---------------------------------------------------------------------------
// Stage status helpers
// ---------------------------------------------------------------------------

function StageIcon({ status }: { status: PipelineStage["status"] }) {
  switch (status) {
    case "idle":    return <Circle className="h-5 w-5 text-muted-foreground/50" />;
    case "running": return <Loader2 className="h-5 w-5 text-primary animate-spin" />;
    case "done":    return <CheckCircle2 className="h-5 w-5 text-emerald-500" />;
    case "warning": return <TriangleAlert className="h-5 w-5 text-amber-400" />;
    case "error":   return <XCircle className="h-5 w-5 text-destructive" />;
  }
}

function StageBadge({ status }: { status: PipelineStage["status"] }) {
  switch (status) {
    case "idle":
      return <Badge variant="outline" className="text-muted-foreground/50 border-muted-foreground/20">Idle</Badge>;
    case "running":
      return <Badge variant="default" className="bg-primary/20 text-primary hover:bg-primary/30 border-none animate-pulse">Running</Badge>;
    case "done":
      return <Badge variant="success" className="bg-emerald-500/20 text-emerald-500 hover:bg-emerald-500/30 border-none">Done</Badge>;
    case "warning":
      return <Badge variant="outline" className="bg-amber-400/15 text-amber-400 hover:bg-amber-400/25 border-amber-400/30">Done (с оговорками)</Badge>;
    case "error":
      return <Badge variant="destructive" className="bg-destructive/20 text-destructive hover:bg-destructive/30 border-none">Error</Badge>;
  }
}

// ---------------------------------------------------------------------------
// Secret field definitions — add new keys here only
// ---------------------------------------------------------------------------

const SECRET_FIELDS = [
  {
    key: "VOICER_API_KEY",
    label: "Voicer API Key",
    description: "Used in stage 2 (text-to-speech). Get it from voicer.mat3u.com.",
    stage: 2,
  },
  {
    key: "ATLAS_CLOUD_API_KEY",
    label: "Atlas Cloud API Key",
    description: "Used in stage 7 (image generation via Atlas Cloud). Get it from atlascloud.ai.",
    stage: 7,
  },
];

// ---------------------------------------------------------------------------
// Settings panel component
// ---------------------------------------------------------------------------

function SettingsPanel() {
  const { data: statusData, isLoading } = useSecretsStatus();
  const saveSecrets = useSaveSecrets();

  // Local draft values (empty = "not changing this key")
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [visible, setVisible] = useState<Record<string, boolean>>({});

  const handleSave = () => {
    const payload: Record<string, string> = {};
    for (const { key } of SECRET_FIELDS) {
      if (drafts[key] !== undefined) payload[key] = drafts[key];
    }
    if (Object.keys(payload).length === 0) {
      toast.info("Нет изменений для сохранения");
      return;
    }
    saveSecrets.mutate(payload, {
      onSuccess: () => {
        setDrafts({});
        toast.success("API-ключи сохранены", {
          description: "Значения будут использованы при следующем запуске стадий.",
        });
      },
      onError: (err) => {
        toast.error("Ошибка сохранения", {
          description: err instanceof Error ? err.message : "Unknown error",
        });
      },
    });
  };

  const hasChanges = Object.values(drafts).some((v) => v !== undefined);

  return (
    <div className="p-6 flex flex-col gap-6">
      <p className="text-xs text-muted-foreground leading-relaxed">
        Ключи хранятся в защищённом локальном файле{" "}
        <code className="font-mono bg-muted/40 px-1 py-0.5 rounded">.local_secrets.json</code>{" "}
        (не попадает в git) и имеют приоритет над Replit Secrets.
        При сохранении не требуется перезапуск — значения подхватываются при следующем запуске стадии.
      </p>

      <div className="flex flex-col gap-4">
        {SECRET_FIELDS.map(({ key, label, description, stage }) => {
          const keyStatus = statusData?.keys[key];
          const isDraft = drafts[key] !== undefined;
          const isVisible = visible[key] ?? false;

          return (
            <div key={key} className="flex flex-col gap-1.5">
              <div className="flex items-center justify-between">
                <label className="text-sm font-medium flex items-center gap-2">
                  {label}
                  <span className="font-mono text-[10px] text-muted-foreground/60 bg-muted/30 px-1.5 py-0.5 rounded">
                    stage {String(stage).padStart(2, "0")}
                  </span>
                </label>
                {/* Status badge — only shown when not drafting */}
                {!isDraft && (
                  isLoading ? (
                    <span className="text-xs text-muted-foreground/50">…</span>
                  ) : keyStatus?.set ? (
                    <span className="flex items-center gap-1 text-xs text-emerald-500">
                      <CheckCircle2 className="h-3 w-3" />
                      задан
                      {keyStatus.source === "env" && (
                        <span className="text-[10px] text-muted-foreground ml-1">(Replit Secrets)</span>
                      )}
                      {keyStatus.source === "local" && (
                        <span className="text-[10px] text-muted-foreground ml-1">(local)</span>
                      )}
                    </span>
                  ) : (
                    <span className="flex items-center gap-1 text-xs text-muted-foreground/50">
                      <Circle className="h-3 w-3" />
                      не задан
                    </span>
                  )
                )}
              </div>

              <p className="text-[11px] text-muted-foreground leading-snug">{description}</p>

              <div className="relative flex items-center gap-2">
                {isDraft ? (
                  // User is actively typing a new value
                  <>
                    <div className="relative flex-1">
                      <Input
                        type={isVisible ? "text" : "password"}
                        value={drafts[key]}
                        onChange={(e) => setDrafts((d) => ({ ...d, [key]: e.target.value }))}
                        placeholder={`Введите ${label}…`}
                        className="pr-10 font-mono text-sm bg-background/50 border-border/40 focus-visible:ring-primary/50"
                        autoComplete="off"
                        spellCheck={false}
                      />
                      <button
                        type="button"
                        onClick={() => setVisible((v) => ({ ...v, [key]: !v[key] }))}
                        className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground transition-colors"
                        tabIndex={-1}
                      >
                        {isVisible ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                      </button>
                    </div>
                    <button
                      type="button"
                      onClick={() => setDrafts((d) => { const n = { ...d }; delete n[key]; return n; })}
                      className="text-xs text-muted-foreground hover:text-foreground transition-colors px-2 py-1 rounded hover:bg-muted/30"
                    >
                      Отмена
                    </button>
                  </>
                ) : (
                  // Show masked value and "change" button
                  <button
                    type="button"
                    onClick={() => setDrafts((d) => ({ ...d, [key]: "" }))}
                    className="w-full flex items-center justify-between px-3 py-2 rounded-md border border-border/30 bg-background/30 hover:border-border/60 hover:bg-background/50 transition-colors text-left group"
                  >
                    <span className="font-mono text-sm text-muted-foreground tracking-widest">
                      {keyStatus?.set ? "●●●●●●●●●●●●" : <span className="text-muted-foreground/40 not-italic text-xs">— не задан —</span>}
                    </span>
                    <span className="text-xs text-muted-foreground group-hover:text-foreground transition-colors">
                      изменить
                    </span>
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>

      <div className="flex justify-end pt-2">
        <Button
          onClick={handleSave}
          disabled={!hasChanges || saveSecrets.isPending}
          className="gap-2"
        >
          {saveSecrets.isPending ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Save className="h-4 w-4" />
          )}
          Сохранить ключи
        </Button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Images panel — style references + Atlas Cloud generation ("Генерация картинок")
// ---------------------------------------------------------------------------

function ReferenceSlotCard({ slot, label }: { slot: ReferenceSlot; label: string }) {
  const { data } = useReferences();
  const uploadRef = useUploadReference();
  const deleteRef = useDeleteReference();
  const inputRef = useRef<HTMLInputElement>(null);
  const record = data?.references[slot];

  const handleFile = (file: File | undefined) => {
    if (!file) return;
    uploadRef.mutate(
      { slot, file },
      {
        onSuccess: () => toast.success(`«${label}» загружен`),
        onError: (err) =>
          toast.error(`Не удалось загрузить «${label}»`, {
            description: err instanceof Error ? err.message : "Unknown error",
          }),
      },
    );
  };

  const handleDelete = () => {
    deleteRef.mutate(slot, {
      onSuccess: () => toast.success(`«${label}» удалён`),
      onError: (err) =>
        toast.error(`Не удалось удалить «${label}»`, {
          description: err instanceof Error ? err.message : "Unknown error",
        }),
    });
  };

  return (
    <div className="flex flex-col gap-2 p-3 rounded-md border border-border/30 bg-background/30">
      <div className="flex items-center justify-between">
        <span className="text-sm font-medium">{label}</span>
        {record ? (
          <span className="flex items-center gap-1 text-xs text-emerald-500">
            <CheckCircle2 className="h-3 w-3" /> загружен
          </span>
        ) : (
          <span className="flex items-center gap-1 text-xs text-muted-foreground/50">
            <Circle className="h-3 w-3" /> не загружен
          </span>
        )}
      </div>

      <div className="aspect-video rounded bg-muted/20 border border-border/20 overflow-hidden flex items-center justify-center">
        {record ? (
          <img src={record.url} alt={label} className="w-full h-full object-cover" />
        ) : (
          <ImagePlus className="h-6 w-6 text-muted-foreground/30" />
        )}
      </div>

      <input
        ref={inputRef}
        type="file"
        accept="image/*"
        className="hidden"
        onChange={(e) => handleFile(e.target.files?.[0])}
      />
      <div className="flex items-center gap-2">
        <Button
          variant="outline"
          size="sm"
          className="gap-2 flex-1"
          disabled={uploadRef.isPending}
          onClick={() => inputRef.current?.click()}
        >
          {uploadRef.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
          {record ? "Заменить" : "Загрузить"}
        </Button>
        {record && (
          <Button
            variant="outline"
            size="sm"
            className="text-destructive border-destructive/20 hover:bg-destructive/10"
            disabled={deleteRef.isPending}
            onClick={handleDelete}
          >
            {deleteRef.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
          </Button>
        )}
      </div>
    </div>
  );
}

function ImageGenEntryRow({ entry, onRetry }: { entry: ImageGenEntry; onRetry?: () => void }) {
  const statusColor =
    entry.status === "completed"
      ? "text-emerald-500"
      : entry.status === "failed"
      ? "text-destructive"
      : entry.status === "processing"
      ? "text-primary"
      : "text-muted-foreground/50";

  return (
    <div className="flex items-center gap-3 px-3 py-2 border-b border-border/10 last:border-none">
      <span className="font-mono text-xs text-muted-foreground w-12 flex-none">
        #{String(entry.index).padStart(4, "0")}
      </span>
      <div className="h-10 w-16 flex-none rounded bg-muted/20 border border-border/20 overflow-hidden flex items-center justify-center">
        {entry.status === "completed" ? (
          <img
            src={`/api/image-gen/preview/${entry.index}`}
            alt={`#${entry.index}`}
            className="w-full h-full object-cover"
          />
        ) : entry.status === "processing" ? (
          <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" />
        ) : entry.status === "failed" ? (
          <XCircle className="h-3.5 w-3.5 text-destructive" />
        ) : (
          <Circle className="h-3.5 w-3.5 text-muted-foreground/30" />
        )}
      </div>
      <p className="flex-1 text-xs text-muted-foreground truncate" title={entry.prompt_text}>
        {entry.prompt_text}
      </p>
      <span className={`text-[11px] font-mono flex-none ${statusColor}`}>{entry.status}</span>
      {entry.error && (
        <span className="text-[10px] text-destructive font-mono max-w-[100px] truncate" title={entry.error}>
          {entry.error}
        </span>
      )}
      {entry.status === "failed" && onRetry && (
        <button
          onClick={onRetry}
          title="Повторить"
          className="flex-none p-1 rounded text-muted-foreground border border-border/30 hover:border-primary/50 hover:text-primary hover:bg-primary/5 transition-colors"
        >
          <RefreshCw className="h-3 w-3" />
        </button>
      )}
    </div>
  );
}

function ImagesPanel({
  promptsText,
  setPromptsText,
  isRunning,
  masterPromptText,
  setMasterPromptText,
  onSaveMasterPrompt,
}: {
  promptsText: string;
  setPromptsText: (text: string) => void;
  isRunning: boolean;
  masterPromptText: string;
  setMasterPromptText: (text: string) => void;
  onSaveMasterPrompt: () => void;
}) {
  const { data: genStatus } = useImageGenStatus();
  const retryMutation = useRetryImageGen();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const promptCount = promptsText
    .split("\n")
    .filter((line) => /^\d+[.)]\s/.test(line.trim()))
    .length;

  const summary = genStatus?.summary;
  const entries = genStatus?.entries ?? [];

  const handleFileUpload = async (file: File | undefined) => {
    if (!file) return;
    const text = await file.text();
    setPromptsText(text);
  };

  return (
    <div className="p-6 flex flex-col gap-6">

      {/* Master prompt */}
      <div className="flex flex-col gap-3">
        <h3 className="text-sm font-medium uppercase tracking-wider text-muted-foreground">
          Мастер-промт
        </h3>
        <p className="text-[11px] text-muted-foreground leading-snug">
          Общий стиль для всех картинок. Итоговый промт каждой сцены: <span className="font-mono">[мастер]↵↵[сцена]</span>. Референс&nbsp;1 — визуальный эталон стиля.
        </p>
        <Textarea
          value={masterPromptText}
          onChange={(e) => setMasterPromptText(e.target.value)}
          placeholder="Стиль изображений, язык подписей, цветовая палитра, формат..."
          className="min-h-[80px] font-mono text-xs leading-relaxed resize-none bg-background/50 border-border/40 focus-visible:ring-primary/50"
          disabled={isRunning}
        />
        <Button
          variant="outline"
          size="sm"
          className="self-start gap-2"
          onClick={onSaveMasterPrompt}
          disabled={isRunning}
        >
          <Save className="h-3.5 w-3.5" />
          Сохранить мастер-промт
        </Button>
      </div>

      {/* Style references */}
      <div className="flex flex-col gap-3">
        <h3 className="text-sm font-medium uppercase tracking-wider text-muted-foreground">
          Референсы стиля
        </h3>
        <p className="text-[11px] text-muted-foreground leading-snug">
          Место для 1–3 референсов, отправляемых в каждый запрос Atlas Cloud. Можно использовать один
          или несколько — слоты без загруженного файла не отправляются. Хранятся с постоянным публичным
          URL — загружаются один раз.
        </p>
        <div className="grid grid-cols-3 gap-3">
          {REFERENCE_SLOTS.map(({ slot, label }) => (
            <ReferenceSlotCard key={slot} slot={slot} label={label} />
          ))}
        </div>
      </div>

      {/* Prompts + generation control */}
      <div className="flex flex-col gap-3">
        <h3 className="text-sm font-medium uppercase tracking-wider text-muted-foreground">
          Генерация картинок
        </h3>
        <p className="text-[11px] text-muted-foreground leading-snug">
          Нумерованный список промтов (1. ... 2. ... и т.д.) — загрузите .txt файл или вставьте текст.
        </p>

        <input
          ref={fileInputRef}
          type="file"
          accept=".txt"
          className="hidden"
          onChange={(e) => handleFileUpload(e.target.files?.[0])}
        />
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            className="gap-2"
            onClick={() => fileInputRef.current?.click()}
            disabled={isRunning}
          >
            <Upload className="h-3.5 w-3.5" />
            Загрузить файл
          </Button>
          {summary && (
            <span className="text-xs font-mono text-muted-foreground ml-auto">
              {summary.completed}/{summary.total}
            </span>
          )}
        </div>

        <Textarea
          value={promptsText}
          onChange={(e) => setPromptsText(e.target.value)}
          placeholder={"1. Первый промт...\n2. Второй промт..."}
          className="min-h-[140px] font-mono text-xs leading-relaxed resize-none bg-background/50 border-border/40 focus-visible:ring-primary/50"
          disabled={isRunning}
        />

        {promptCount > 0 && (
          <p className="text-[11px] font-mono text-muted-foreground">
            {promptCount} промт{promptCount === 1 ? "" : promptCount < 5 ? "а" : "ов"} → расч. стоимость ≈ ${(promptCount * 0.010635).toFixed(4)}
          </p>
        )}

        <div className="flex items-center gap-1.5 text-xs font-mono text-muted-foreground">
          <DollarSign className="h-3.5 w-3.5" />
          {(summary?.total_cost_usd ?? 0).toFixed(4)} USD
          {summary && summary.failed > 0 && (
            <span className="text-destructive ml-2">{summary.failed} ошибок</span>
          )}
        </div>

        {genStatus?.error && (
          <div className="p-3 rounded bg-destructive/10 border border-destructive/20 text-xs font-mono text-destructive whitespace-pre-wrap break-all">
            {genStatus.error}
          </div>
        )}

        {entries.length > 0 && (
          <div className="rounded-md border border-border/30 bg-background/20 max-h-[360px] overflow-y-auto">
            {entries.map((entry) => (
              <ImageGenEntryRow
                key={entry.index}
                entry={entry}
                onRetry={entry.status === "failed" ? () => {
                  retryMutation.mutate(entry.index, {
                    onError: (err) => toast.error("Не удалось повторить", { description: err.message }),
                    onSuccess: (data) => toast.success(data.message ?? `Промт #${entry.index} перезапущен`),
                  });
                } : undefined}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------

type RightTab = "stages" | "images" | "settings";

export default function Home() {
  const { data: scriptData } = useScript();
  const { data: promptsData } = usePrompts();
  const { data: masterPromptData } = useMasterPrompt();
  const saveMasterPromptMutation = useSaveMasterPrompt();
  const { data: statusData, isError: isStatusError } = usePipelineStatus();
  const runPipeline = useRunPipeline();
  const runFromStage = useRunFromStage();
  const resetPipeline = useResetPipeline();

  const [scriptText, setScriptText] = useState("");
  const scriptInitialized = useRef(false);
  const [promptsText, setPromptsText] = useState("");
  const promptsInitialized = useRef(false);
  const [masterPromptText, setMasterPromptText] = useState("");
  const masterPromptInitialized = useRef(false);
  const [rightTab, setRightTab] = useState<RightTab>("stages");

  useEffect(() => {
    if (scriptData && !scriptInitialized.current) {
      setScriptText(scriptData.text);
      scriptInitialized.current = true;
    }
  }, [scriptData]);

  useEffect(() => {
    if (promptsData && !promptsInitialized.current) {
      setPromptsText(promptsData.text);
      promptsInitialized.current = true;
    }
  }, [promptsData]);

  useEffect(() => {
    if (masterPromptData && !masterPromptInitialized.current) {
      setMasterPromptText(masterPromptData.text);
      masterPromptInitialized.current = true;
    }
  }, [masterPromptData]);

  const handleSaveMasterPrompt = () => {
    saveMasterPromptMutation.mutate(masterPromptText, {
      onSuccess: () => toast.success("Мастер-промт сохранён"),
      onError: (err) => toast.error("Не удалось сохранить мастер-промт", {
        description: err instanceof Error ? err.message : "Unknown error",
      }),
    });
  };

  const stages = statusData?.stages || Array.from({ length: 11 }).map((_, i) => ({
    stage: i + 1,
    label: `Stage ${i + 1}`,
    status: "idle" as const,
    error: null,
  }));

  const isRunning = statusData?.running || false;
  const stage11 = stages.find(s => s.stage === 11);
  const isQCReady = stage11?.status === "done";

  const { data: qcData } = useQcReport(isQCReady);

  const handleRun = () => {
    runPipeline.mutate({ text: scriptText, imagePromptsText: promptsText || undefined }, {
      onError: (err) => {
        toast.error("Failed to start run", {
          description: err instanceof Error ? err.message : "Unknown error",
        });
      },
    });
  };

  const handleReset = () => {
    resetPipeline.mutate(undefined, {
      onSuccess: () => toast.success("Pipeline reset successfully"),
      onError: (err) => {
        toast.error("Reset failed", {
          description: err instanceof Error ? err.message : "Unknown error",
        });
      },
    });
  };

  return (
    <div className="min-h-[100dvh] w-full bg-background text-foreground flex flex-col font-sans">
      {/* ------------------------------------------------------------------ */}
      {/* Header                                                              */}
      {/* ------------------------------------------------------------------ */}
      <header className="flex-none h-16 border-b border-border/40 px-6 flex items-center justify-between bg-card/50 backdrop-blur-sm sticky top-0 z-10">
        <div className="flex items-center gap-3">
          <div className="h-8 w-8 rounded bg-primary/20 flex items-center justify-center">
            <Play className="h-4 w-4 text-primary" />
          </div>
          <div>
            <h1 className="font-semibold tracking-tight">AutoVid Pipeline</h1>
            <p className="text-xs text-muted-foreground font-mono">
              system.status // {isRunning ? "active" : "idle"}
            </p>
          </div>
        </div>

        <AlertDialog>
          <AlertDialogTrigger asChild>
            <Button
              variant="outline"
              size="sm"
              className="gap-2 text-destructive border-destructive/20 hover:bg-destructive/10 hover:text-destructive"
            >
              <RotateCcw className="h-4 w-4" />
              Start Over
            </Button>
          </AlertDialogTrigger>
          <AlertDialogContent className="border-border/40 bg-card">
            <AlertDialogHeader>
              <AlertDialogTitle>Reset entire pipeline?</AlertDialogTitle>
              <AlertDialogDescription>
                This action is irreversible. All intermediate files, generated media, and current
                progress will be permanently deleted. You will need to start from stage 1.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel className="border-border/40 hover:bg-accent/50">Cancel</AlertDialogCancel>
              <AlertDialogAction
                onClick={handleReset}
                className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              >
                Yes, obliterate progress
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </header>

      {/* ------------------------------------------------------------------ */}
      {/* Main grid                                                           */}
      {/* ------------------------------------------------------------------ */}
      <main className="flex-1 p-6 grid grid-cols-1 lg:grid-cols-2 gap-6 max-w-[1600px] mx-auto w-full">

        {/* Left Column: Script & QC */}
        <div className="flex flex-col gap-6 h-[calc(100vh-8rem)]">
          <Card className="flex flex-col border-border/40 bg-card/40 backdrop-blur flex-none">
            <CardHeader className="pb-4">
              <CardTitle className="text-sm font-medium uppercase tracking-wider text-muted-foreground">
                Source Material
              </CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-4">
              <Textarea
                value={scriptText}
                onChange={(e) => setScriptText(e.target.value)}
                placeholder="Enter script text here..."
                className="min-h-[300px] font-mono text-sm leading-relaxed resize-none bg-background/50 border-border/40 focus-visible:ring-primary/50"
                disabled={isRunning}
              />

              {runPipeline.error && (
                <div className="flex items-start gap-3 p-3 rounded-md border border-destructive/20 bg-destructive/10 text-destructive text-sm">
                  <AlertCircle className="h-4 w-4 mt-0.5 flex-shrink-0" />
                  <div className="font-mono">
                    {runPipeline.error instanceof Error ? runPipeline.error.message : "Run failed"}
                  </div>
                </div>
              )}
            </CardContent>
            <CardFooter className="pt-0 justify-end">
              <Button
                onClick={handleRun}
                disabled={isRunning || !scriptText.trim() || runPipeline.isPending}
                className="gap-2 shadow-lg shadow-primary/20"
              >
                {isRunning ? (
                  <><Loader2 className="h-4 w-4 animate-spin" />Pipeline Running...</>
                ) : (
                  <><Play className="h-4 w-4 fill-current" />Run Pipeline</>
                )}
              </Button>
            </CardFooter>
          </Card>

          {isQCReady && qcData?.available && (
            <Card className="flex flex-col border-border/40 bg-card/40 backdrop-blur flex-1 overflow-hidden">
              <CardHeader className="pb-4 flex-none border-b border-border/20">
                <div className="flex items-center justify-between">
                  <CardTitle className="text-sm font-medium uppercase tracking-wider text-emerald-500 flex items-center gap-2">
                    <CheckCircle2 className="h-4 w-4" />
                    QC Report
                  </CardTitle>
                  {qcData.video_available && (
                    <Button asChild size="sm" className="gap-2 bg-emerald-500 hover:bg-emerald-600 text-white shadow-lg shadow-emerald-500/20">
                      <a href="/api/pipeline/download" download>
                        <Download className="h-4 w-4" />
                        Download Video
                      </a>
                    </Button>
                  )}
                </div>
              </CardHeader>
              <CardContent className="p-0 overflow-hidden relative flex-1">
                <ScrollArea className="h-full w-full">
                  <div className="p-6">
                    <pre className="font-mono text-[13px] text-muted-foreground whitespace-pre-wrap leading-relaxed">
                      {qcData.report_text || "No report text available."}
                    </pre>
                  </div>
                </ScrollArea>
              </CardContent>
            </Card>
          )}
        </div>

        {/* Right Column: tabbed between Stages and Settings */}
        <Card className="flex flex-col border-border/40 bg-card/40 backdrop-blur h-[calc(100vh-8rem)]">
          {/* Tab bar */}
          <CardHeader className="pb-0 flex-none border-b border-border/20">
            <div className="flex items-center justify-between mb-3">
              <div className="flex gap-1">
                <button
                  onClick={() => setRightTab("stages")}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                    rightTab === "stages"
                      ? "bg-primary/10 text-primary"
                      : "text-muted-foreground hover:text-foreground hover:bg-muted/30"
                  }`}
                >
                  <Activity className="h-3.5 w-3.5" />
                  Pipeline
                </button>
                <button
                  onClick={() => setRightTab("images")}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                    rightTab === "images"
                      ? "bg-primary/10 text-primary"
                      : "text-muted-foreground hover:text-foreground hover:bg-muted/30"
                  }`}
                >
                  <Images className="h-3.5 w-3.5" />
                  Картинки
                </button>
                <button
                  onClick={() => setRightTab("settings")}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                    rightTab === "settings"
                      ? "bg-primary/10 text-primary"
                      : "text-muted-foreground hover:text-foreground hover:bg-muted/30"
                  }`}
                >
                  <KeyRound className="h-3.5 w-3.5" />
                  API Keys
                </button>
              </div>

              {rightTab === "stages" && (
                <div className="flex items-center gap-2">
                  {isRunning && (
                    <Badge variant="outline" className="animate-pulse border-primary text-primary bg-primary/10">
                      Active
                    </Badge>
                  )}
                  {isStatusError && (
                    <Badge variant="destructive" className="bg-destructive/20 text-destructive border-none">
                      <AlertCircle className="h-3 w-3 mr-1" /> API Disconnected
                    </Badge>
                  )}
                </div>
              )}
            </div>
          </CardHeader>

          {/* Tab content */}
          <CardContent className="p-0 overflow-hidden flex-1 relative">

            {/* ---- STAGES TAB ---- */}
            {rightTab === "stages" && (
              <ScrollArea className="h-full w-full">
                <div className="p-8 pb-12">
                  <div className="relative">
                    <div className="absolute left-2.5 top-2.5 bottom-2.5 w-px bg-border/40" />
                    <div className="flex flex-col gap-6">
                      {stages.map((stage) => {
                        const isActive   = stage.status === "running";
                        const isError    = stage.status === "error";
                        const isDone     = stage.status === "done";
                        const isWarning  = stage.status === "warning";
                        const isFinished = isDone || isWarning;

                        return (
                          <div key={stage.stage} className="relative pl-10 group">
                            <div className="absolute left-0 top-0.5 bg-card rounded-full ring-4 ring-card">
                              <StageIcon status={stage.status} />
                            </div>

                            <div className="flex flex-col gap-2">
                              <div className="flex items-center gap-3">
                                <span className={`font-mono text-xs opacity-50 ${isActive || isFinished || isError ? "text-foreground opacity-100" : ""}`}>
                                  {String(stage.stage).padStart(2, "0")}
                                </span>
                                <span className={`font-medium ${isActive ? "text-primary" : isError ? "text-destructive" : isWarning ? "text-amber-400" : isFinished ? "text-foreground" : "text-muted-foreground"}`}>
                                  {stage.label}
                                </span>
                                <StageBadge status={stage.status} />

                                {!isRunning && (isFinished || isError) && (
                                  <button
                                    onClick={() =>
                                      runFromStage.mutate(stage.stage, {
                                        onError: (err) =>
                                          toast.error(`Не удалось перезапустить стадию ${stage.stage}`, {
                                            description: err instanceof Error ? err.message : "Unknown error",
                                          }),
                                      })
                                    }
                                    disabled={runFromStage.isPending}
                                    title={`Перезапустить начиная со стадии ${stage.stage}`}
                                    className="ml-auto flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-mono text-muted-foreground border border-border/30 hover:border-primary/50 hover:text-primary hover:bg-primary/5 transition-colors opacity-0 group-hover:opacity-100 disabled:opacity-30 disabled:cursor-not-allowed"
                                  >
                                    <RefreshCw className="h-3 w-3" />
                                    restart from here
                                  </button>
                                )}
                              </div>

                              {/* Progress bar */}
                              {isActive && stage.progress != null && (
                                <div className="mt-1 flex flex-col gap-1">
                                  <div className="w-full h-1.5 bg-muted/40 rounded-full overflow-hidden">
                                    <div
                                      className="h-full bg-primary rounded-full transition-all duration-500"
                                      style={{ width: `${Math.round(stage.progress * 100)}%` }}
                                    />
                                  </div>
                                  {stage.progress_message && (
                                    <p className="text-[11px] font-mono text-muted-foreground truncate">
                                      {stage.progress_message}
                                    </p>
                                  )}
                                </div>
                              )}

                              {/* Warning block */}
                              {isWarning && stage.warning && (
                                <div className="mt-1 p-3 rounded bg-amber-400/10 border border-amber-400/25 flex items-start gap-2">
                                  <TriangleAlert className="h-3.5 w-3.5 text-amber-400 flex-shrink-0 mt-0.5" />
                                  <p className="text-xs font-mono text-amber-400 leading-relaxed">
                                    {stage.warning}
                                  </p>
                                </div>
                              )}

                              {/* Error block */}
                              {stage.error && (
                                <div className="mt-1 p-3 rounded bg-destructive/10 border border-destructive/20 overflow-x-auto">
                                  <pre className="text-xs font-mono text-destructive whitespace-pre-wrap break-all">
                                    {stage.error}
                                  </pre>
                                </div>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </div>
              </ScrollArea>
            )}

            {/* ---- IMAGES TAB ---- */}
            {rightTab === "images" && (
              <ScrollArea className="h-full w-full">
                <ImagesPanel
                  promptsText={promptsText}
                  setPromptsText={setPromptsText}
                  isRunning={isRunning}
                  masterPromptText={masterPromptText}
                  setMasterPromptText={setMasterPromptText}
                  onSaveMasterPrompt={handleSaveMasterPrompt}
                />
              </ScrollArea>
            )}

            {/* ---- SETTINGS TAB ---- */}
            {rightTab === "settings" && (
              <ScrollArea className="h-full w-full">
                <SettingsPanel />
              </ScrollArea>
            )}

          </CardContent>
        </Card>
      </main>
    </div>
  );
}
