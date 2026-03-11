import { useCallback } from "react";
import { UploadCloud, FileText, File, X, Sparkles } from "lucide-react";
import { motion, AnimatePresence } from "framer-motion";
import { useDropzone } from "react-dropzone";
import { useChecker } from "@/hooks/use-checker";
import { LoadingOverlay } from "@/components/ui/LoadingOverlay";
import { ResultsDashboard } from "@/components/report/ResultsDashboard";
import { cn, formatBytes } from "@/lib/utils";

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

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: {
      'application/pdf': ['.pdf'],
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx']
    },
    maxFiles: 1
  });

  if (result) {
    return (
      <div className="min-h-[calc(100vh-4rem)] max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        <ResultsDashboard result={result} onReset={handleReset} />
      </div>
    );
  }

  return (
    <div className="min-h-[calc(100vh-4rem)] w-full flex items-center justify-center py-12 px-4 relative overflow-hidden">
      {/* Background Image requested in requirements */}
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
            Upload your chemistry lab report to instantly check calculations, cross-reference substance properties, and ensure academic originality.
          </p>
        </div>

        <div className="glass-card rounded-3xl p-2 shadow-2xl relative">
          <AnimatePresence>
            {isPending && <LoadingOverlay />}
          </AnimatePresence>

          <div className="flex p-1 bg-secondary/50 rounded-2xl mb-6 border border-border/50">
            <button
              onClick={() => setMode("file")}
              className={cn(
                "flex-1 flex items-center justify-center gap-2 py-3 px-4 rounded-xl font-medium transition-all",
                mode === "file" ? "bg-white text-primary shadow-sm" : "text-muted-foreground hover:text-foreground"
              )}
            >
              <UploadCloud className="w-5 h-5" />
              Upload Document
            </button>
            <button
              onClick={() => setMode("text")}
              className={cn(
                "flex-1 flex items-center justify-center gap-2 py-3 px-4 rounded-xl font-medium transition-all",
                mode === "text" ? "bg-white text-primary shadow-sm" : "text-muted-foreground hover:text-foreground"
              )}
            >
              <FileText className="w-5 h-5" />
              Paste Raw Text
            </button>
          </div>

          <div className="p-4 sm:p-6 bg-card rounded-2xl border border-border/50 shadow-inner">
            {mode === "file" ? (
              <div 
                {...getRootProps()} 
                className={cn(
                  "border-2 border-dashed rounded-2xl flex flex-col items-center justify-center transition-all duration-200 cursor-pointer min-h-[300px]",
                  isDragActive ? "border-primary bg-primary/5" : "border-border hover:border-primary/50 hover:bg-secondary/20",
                  file ? "border-solid bg-secondary/10" : ""
                )}
              >
                <input {...getInputProps()} />
                
                {file ? (
                  <div className="text-center p-8 w-full max-w-md">
                    <div className="mx-auto w-16 h-16 bg-primary/10 text-primary rounded-2xl flex items-center justify-center mb-4">
                      <File className="w-8 h-8" />
                    </div>
                    <h3 className="font-semibold text-foreground truncate px-4" title={file.name}>
                      {file.name}
                    </h3>
                    <p className="text-sm text-muted-foreground mt-1">{formatBytes(file.size)}</p>
                    
                    <button 
                      onClick={(e) => { e.stopPropagation(); setFile(null); }}
                      className="mt-6 text-sm text-destructive hover:bg-destructive/10 px-4 py-2 rounded-lg transition-colors flex items-center gap-2 mx-auto font-medium"
                    >
                      <X className="w-4 h-4" /> Remove File
                    </button>
                  </div>
                ) : (
                  <div className="text-center p-8">
                    <div className="mx-auto w-20 h-20 bg-secondary text-muted-foreground rounded-full flex items-center justify-center mb-6 shadow-sm border border-border">
                      <UploadCloud className="w-10 h-10" />
                    </div>
                    <h3 className="text-xl font-semibold text-foreground mb-2">Drag & Drop your report</h3>
                    <p className="text-muted-foreground mb-6 max-w-sm mx-auto">
                      Supports .docx and .pdf files up to 10MB
                    </p>
                    <div className="px-6 py-2.5 bg-primary text-primary-foreground font-medium rounded-xl inline-flex shadow-lg shadow-primary/25 hover:shadow-xl transition-all">
                      Browse Files
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="flex flex-col h-[300px]">
                <textarea
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder="Paste your lab report text here... Include sections like Introduction, Methods, Results, and Data."
                  className="flex-1 w-full p-4 rounded-xl border border-border bg-secondary/10 focus:bg-white focus:border-primary focus:ring-4 focus:ring-primary/10 transition-all resize-none font-mono text-sm leading-relaxed"
                />
              </div>
            )}
          </div>

          <div className="mt-6 flex justify-end px-2">
            <button
              onClick={handleSubmit}
              disabled={isPending || (mode === 'file' ? !file : !text.trim())}
              className="flex items-center gap-2 px-8 py-3.5 rounded-xl font-semibold text-white bg-gradient-to-r from-primary to-accent shadow-lg shadow-primary/25 hover:shadow-xl hover:-translate-y-0.5 active:translate-y-0 transition-all disabled:opacity-50 disabled:cursor-not-allowed disabled:transform-none"
            >
              <Sparkles className="w-5 h-5" />
              Analyze Report
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
