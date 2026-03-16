import { motion } from "framer-motion";
import { Beaker, RefreshCw, ScanLine } from "lucide-react";

type LoadingMode = "file" | "text" | "photo";

const CONFIG: Record<LoadingMode, { title: string; subtitle: string; color: string; borderColor: string }> = {
  file: {
    title: "Анализирую отчёт...",
    subtitle: "Сверка с базой данных",
    color: "text-primary bg-primary/10",
    borderColor: "border-primary/30",
  },
  text: {
    title: "Проверяю текст...",
    subtitle: "Проверка уравнений и расчётов",
    color: "text-primary bg-primary/10",
    borderColor: "border-primary/30",
  },
  photo: {
    title: "OCR: распознавание текста...",
    subtitle: "Tesseract · русский + английский",
    color: "text-violet-600 bg-violet-100",
    borderColor: "border-violet-400/40",
  },
};

export function LoadingOverlay({ mode = "file" }: { mode?: LoadingMode }) {
  const cfg = CONFIG[mode];
  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      className="absolute inset-0 z-10 flex flex-col items-center justify-center bg-white/90 backdrop-blur-sm rounded-2xl"
    >
      <div className="relative">
        <motion.div
          animate={{ rotate: 360 }}
          transition={{ duration: 3, repeat: Infinity, ease: "linear" }}
          className={`absolute inset-0 rounded-full border-t-2 ${cfg.borderColor} w-16 h-16 -ml-2 -mt-2`}
        />
        <div className={`${cfg.color} p-4 rounded-full`}>
          {mode === "photo"
            ? <ScanLine className="w-8 h-8 animate-pulse" />
            : <Beaker className="w-8 h-8 animate-pulse" />
          }
        </div>
      </div>
      <h3 className="mt-6 text-lg font-display font-semibold text-foreground">{cfg.title}</h3>
      <div className="flex items-center gap-2 mt-2 text-sm text-muted-foreground">
        <RefreshCw className="w-3 h-3 animate-spin" />
        <span>{cfg.subtitle}</span>
      </div>
    </motion.div>
  );
}
