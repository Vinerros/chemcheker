import { useCallback } from "react";
import { UploadCloud, FileText, File, X, Sparkles, Camera, Image as ImageIcon } from "lucide-react";
import { motion, AnimatePresence } from "framer-motion";
import { useDropzone } from "react-dropzone";
import { useChecker } from "@/hooks/use-checker";
import { LoadingOverlay } from "@/components/ui/LoadingOverlay";
import { ResultsDashboard } from "@/components/report/ResultsDashboard";
import { cn, formatBytes } from "@/lib/utils";

const IMAGE_EXTS = [".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp", ".gif"];
const isImageFile = (f: File) => IMAGE_EXTS.some(ext => f.name.toLowerCase().endsWith(ext));

export default function Home() {
  const { 
    mode, setMode, 
    file, setFile, 
    text, setText, 
    isPending, result, 
    handleSubmit, handleReset 
  } = useChecker();

  const onDrop = useCallback((acceptedFiles: File[]) => {
    if (acceptedFiles.length > 0) {
      setFile(acceptedFiles[0]);
    }
  }, [setFile]);

  const docDropzone = useDropzone({
    onDrop,
    accept: {
      'application/pdf': ['.pdf'],
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx'],
      'text/plain': ['.txt'],
    },
    maxFiles: 1,
  });

  const imgDropzone = useDropzone({
    onDrop,
    accept: {
      'image/jpeg': ['.jpg', '.jpeg'],
      'image/png': ['.png'],
      'image/bmp': ['.bmp'],
      'image/tiff': ['.tiff', '.tif'],
      'image/webp': ['.webp'],
      'image/gif': ['.gif'],
    },
    maxFiles: 1,
  });

  const activeDropzone = mode === "photo" ? imgDropzone : docDropzone;
  const { getRootProps, getInputProps, isDragActive } = activeDropzone;

  if (result) {
    return (
      <div className="min-h-[calc(100vh-4rem)] max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        <ResultsDashboard result={result} onReset={handleReset} />
      </div>
    );
  }

  const showFile = file !== null;
  const fileIsImage = file ? isImageFile(file) : false;

  return (
    <div className="min-h-[calc(100vh-4rem)] w-full flex items-center justify-center py-12 px-4 relative overflow-hidden">
      <img
        src={`${import.meta.env.BASE_URL}images/hero-bg.png`}
        alt="Background"
        className="absolute inset-0 w-full h-full object-cover opacity-30 pointer-events-none -z-10"
      />

      <div className="max-w-3xl w-full">
        <div className="text-center mb-10">
          <h1 className="text-4xl md:text-5xl font-display font-bold text-foreground mb-4">
            Automated <span className="text-gradient">Lab Report</span> Analysis
          </h1>
          <p className="text-lg text-muted-foreground max-w-2xl mx-auto">
            Upload a document, paste text, or photograph a handwritten report for instant chemistry checking.
          </p>
        </div>

        <div className="glass-card rounded-3xl p-2 shadow-2xl relative">
          <AnimatePresence>
            {isPending && <LoadingOverlay mode={mode as any} />}
          </AnimatePresence>

          {/* Mode tabs */}
          <div className="flex p-1 bg-secondary/50 rounded-2xl mb-6 border border-border/50 gap-1">
            <button
              onClick={() => { setMode("file"); setFile(null); }}
              className={cn(
                "flex-1 flex items-center justify-center gap-2 py-3 px-3 rounded-xl font-medium transition-all text-sm",
                mode === "file" ? "bg-white text-primary shadow-sm" : "text-muted-foreground hover:text-foreground"
              )}
            >
              <UploadCloud className="w-4 h-4" />
              Документ
            </button>
            <button
              onClick={() => { setMode("photo" as any); setFile(null); }}
              className={cn(
                "flex-1 flex items-center justify-center gap-2 py-3 px-3 rounded-xl font-medium transition-all text-sm",
                mode === "photo" ? "bg-white text-primary shadow-sm" : "text-muted-foreground hover:text-foreground"
              )}
            >
              <Camera className="w-4 h-4" />
              Фото / Рукопись
            </button>
            <button
              onClick={() => setMode("text")}
              className={cn(
                "flex-1 flex items-center justify-center gap-2 py-3 px-3 rounded-xl font-medium transition-all text-sm",
                mode === "text" ? "bg-white text-primary shadow-sm" : "text-muted-foreground hover:text-foreground"
              )}
            >
              <FileText className="w-4 h-4" />
              Текст
            </button>
          </div>

          <div className="p-4 sm:p-6 bg-card rounded-2xl border border-border/50 shadow-inner">
            {mode === "text" ? (
              <div className="flex flex-col h-[300px]">
                <textarea
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder="Вставьте текст лабораторного отчёта сюда... Укажите формулы, уравнения реакций, расчёты."
                  className="flex-1 w-full p-4 rounded-xl border border-border bg-secondary/10 focus:bg-white focus:border-primary focus:ring-4 focus:ring-primary/10 transition-all resize-none font-mono text-sm leading-relaxed"
                />
              </div>
            ) : (
              /* File / Photo drop zone */
              <div
                {...getRootProps()}
                className={cn(
                  "border-2 border-dashed rounded-2xl flex flex-col items-center justify-center transition-all duration-200 cursor-pointer min-h-[300px]",
                  isDragActive
                    ? "border-primary bg-primary/5"
                    : mode === "photo"
                    ? "border-violet-400/60 hover:border-violet-500/70 hover:bg-violet-500/5"
                    : "border-border hover:border-primary/50 hover:bg-secondary/20",
                  showFile ? "border-solid bg-secondary/10" : ""
                )}
              >
                <input {...getInputProps()} />

                {showFile ? (
                  <div className="text-center p-8 w-full max-w-md">
                    {fileIsImage ? (
                      /* Preview image thumbnail */
                      <div className="mx-auto mb-4 w-40 h-32 rounded-xl overflow-hidden border border-border shadow-sm">
                        <img
                          src={URL.createObjectURL(file!)}
                          alt="Preview"
                          className="w-full h-full object-cover"
                        />
                      </div>
                    ) : (
                      <div className="mx-auto w-16 h-16 bg-primary/10 text-primary rounded-2xl flex items-center justify-center mb-4">
                        <File className="w-8 h-8" />
                      </div>
                    )}
                    <h3 className="font-semibold text-foreground truncate px-4" title={file!.name}>
                      {file!.name}
                    </h3>
                    <p className="text-sm text-muted-foreground mt-1">{formatBytes(file!.size)}</p>
                    {fileIsImage && (
                      <p className="text-xs text-violet-600 mt-1 font-medium">
                        OCR: распознавание текста с изображения
                      </p>
                    )}
                    <button
                      onClick={(e) => { e.stopPropagation(); setFile(null); }}
                      className="mt-6 text-sm text-destructive hover:bg-destructive/10 px-4 py-2 rounded-lg transition-colors flex items-center gap-2 mx-auto font-medium"
                    >
                      <X className="w-4 h-4" /> Удалить файл
                    </button>
                  </div>
                ) : mode === "photo" ? (
                  <div className="text-center p-8">
                    <div className="mx-auto w-20 h-20 bg-violet-100 text-violet-500 rounded-full flex items-center justify-center mb-6 shadow-sm border border-violet-200">
                      <Camera className="w-10 h-10" />
                    </div>
                    <h3 className="text-xl font-semibold text-foreground mb-2">
                      Загрузите фото отчёта
                    </h3>
                    <p className="text-muted-foreground mb-3 max-w-sm mx-auto text-sm">
                      Поддерживаются фотографии рукописных и печатных отчётов.<br />
                      Форматы: JPG, PNG, BMP, TIFF, WebP
                    </p>
                    <div className="inline-flex items-center gap-1.5 text-xs bg-violet-50 text-violet-700 border border-violet-200 rounded-full px-3 py-1 mb-5">
                      <ImageIcon className="w-3 h-3" />
                      Tesseract OCR · Русский + Английский
                    </div>
                    <div className="px-6 py-2.5 bg-violet-600 text-white font-medium rounded-xl inline-flex shadow-lg shadow-violet-200 hover:shadow-xl transition-all">
                      Выбрать фото
                    </div>
                  </div>
                ) : (
                  <div className="text-center p-8">
                    <div className="mx-auto w-20 h-20 bg-secondary text-muted-foreground rounded-full flex items-center justify-center mb-6 shadow-sm border border-border">
                      <UploadCloud className="w-10 h-10" />
                    </div>
                    <h3 className="text-xl font-semibold text-foreground mb-2">Перетащите отчёт сюда</h3>
                    <p className="text-muted-foreground mb-6 max-w-sm mx-auto">
                      Форматы: .docx, .pdf, .txt — до 50 МБ
                    </p>
                    <div className="px-6 py-2.5 bg-primary text-primary-foreground font-medium rounded-xl inline-flex shadow-lg shadow-primary/25 hover:shadow-xl transition-all">
                      Выбрать файл
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* OCR info banner */}
          {mode === "photo" && !showFile && (
            <motion.div
              initial={{ opacity: 0, y: -6 }}
              animate={{ opacity: 1, y: 0 }}
              className="mx-4 mt-3 rounded-xl bg-violet-50 border border-violet-200 px-4 py-3 text-sm text-violet-700 flex gap-2 items-start"
            >
              <ImageIcon className="w-4 h-4 mt-0.5 shrink-0" />
              <span>
                Текст будет извлечён автоматически с помощью OCR.
                Для лучшего результата используйте чёткое фото при хорошем освещении.
                Рукописный текст распознаётся с точностью~70–85%.
              </span>
            </motion.div>
          )}

          <div className="mt-6 flex justify-end px-2">
            <button
              onClick={handleSubmit}
              disabled={isPending || (mode === "text" ? !text.trim() : !file)}
              className={cn(
                "flex items-center gap-2 px-8 py-3.5 rounded-xl font-semibold text-white shadow-lg hover:shadow-xl hover:-translate-y-0.5 active:translate-y-0 transition-all disabled:opacity-50 disabled:cursor-not-allowed disabled:transform-none",
                mode === "photo"
                  ? "bg-gradient-to-r from-violet-600 to-purple-600 shadow-violet-200"
                  : "bg-gradient-to-r from-primary to-accent shadow-primary/25"
              )}
            >
              <Sparkles className="w-5 h-5" />
              {mode === "photo" ? "Распознать и проверить" : "Проверить отчёт"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
