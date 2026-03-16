import { useState } from "react";
import { type ReportCheckResult } from "@workspace/api-client-react";
import { motion } from "framer-motion";
import { 
  CheckCircle2, AlertTriangle, XCircle, FileText, 
  Download, ArrowLeft, Beaker, Calculator, Quote, ScanText
} from "lucide-react";
import { IssueCard } from "./IssueCard";
import { cn } from "@/lib/utils";

interface ResultsDashboardProps {
  result: ReportCheckResult;
  onReset: () => void;
}

export function ResultsDashboard({ result, onReset }: ResultsDashboardProps) {
  const [activeTab, setActiveTab] = useState<"issues" | "data" | "originality">("issues");

  const handleDownloadHTML = () => {
    const blob = new Blob([result.htmlReport], { type: 'text/html' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `Report_${result.filename.replace(/\.[^/.]+$/, "")}.html`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const statCards = [
    { label: "Total Checks", value: result.summary.total, icon: FileText, color: "text-primary", bg: "bg-primary/10" },
    { label: "Passed", value: result.summary.passed, icon: CheckCircle2, color: "text-success", bg: "bg-success/10" },
    { label: "Warnings", value: result.summary.warnings, icon: AlertTriangle, color: "text-warning", bg: "bg-warning/10" },
    { label: "Errors", value: result.summary.errors, icon: XCircle, color: "text-destructive", bg: "bg-destructive/10" },
  ];

  return (
    <motion.div 
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-6"
    >
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 glass-card p-4 sm:p-6 rounded-2xl">
        <div>
          <button 
            onClick={onReset}
            className="flex items-center gap-2 text-sm text-muted-foreground hover:text-foreground transition-colors mb-2"
          >
            <ArrowLeft className="w-4 h-4" /> Back to Upload
          </button>
          <h2 className="text-2xl font-display font-bold text-foreground flex items-center gap-3">
            Analysis Results
            {result.summary.errors === 0 ? (
              <span className="bg-success/10 text-success text-sm px-3 py-1 rounded-full flex items-center gap-1">
                <CheckCircle2 className="w-4 h-4" /> Clean
              </span>
            ) : (
              <span className="bg-destructive/10 text-destructive text-sm px-3 py-1 rounded-full flex items-center gap-1">
                <XCircle className="w-4 h-4" /> Issues Found
              </span>
            )}
          </h2>
          <p className="text-muted-foreground text-sm mt-1 flex items-center gap-2">
            <FileText className="w-4 h-4" /> {result.filename}
          </p>
        </div>
        
        <button
          onClick={handleDownloadHTML}
          className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-secondary text-secondary-foreground hover:bg-primary hover:text-primary-foreground font-medium transition-all shadow-sm"
        >
          <Download className="w-4 h-4" />
          Download HTML Report
        </button>
      </div>

      {/* Stats */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {statCards.map((stat, idx) => (
          <motion.div 
            initial={{ opacity: 0, scale: 0.95 }}
            animate={{ opacity: 1, scale: 1 }}
            transition={{ delay: idx * 0.1 }}
            key={stat.label} 
            className="glass-card p-5 rounded-2xl flex items-center gap-4"
          >
            <div className={cn("p-3 rounded-xl", stat.bg, stat.color)}>
              <stat.icon className="w-6 h-6" />
            </div>
            <div>
              <div className="text-sm font-medium text-muted-foreground">{stat.label}</div>
              <div className="text-2xl font-bold font-display text-foreground">{stat.value}</div>
            </div>
          </motion.div>
        ))}
      </div>

      {/* Main Content Area */}
      <div className="glass-card rounded-2xl overflow-hidden flex flex-col min-h-[500px]">
        {/* Tabs */}
        <div className="flex border-b border-border/50 bg-secondary/30 px-2 pt-2 gap-2 overflow-x-auto">
          {[
            { id: "issues", label: `Issues (${result.issues.length})`, icon: AlertTriangle },
            { id: "data", label: "Extracted Data", icon: Beaker },
            { id: "originality", label: "Originality", icon: Quote },
          ].map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id as any)}
              className={cn(
                "flex items-center gap-2 px-6 py-3 rounded-t-xl font-medium text-sm transition-all whitespace-nowrap",
                activeTab === tab.id
                  ? "bg-card text-primary shadow-[0_-2px_10px_rgba(0,0,0,0.05)] border-t border-x border-border/50"
                  : "text-muted-foreground hover:text-foreground hover:bg-secondary/50"
              )}
            >
              <tab.icon className="w-4 h-4" />
              {tab.label}
            </button>
          ))}
        </div>

        {/* Tab Content */}
        <div className="p-6 bg-card flex-1">
          {activeTab === "issues" && (
            <div className="space-y-4">
              {result.issues.length === 0 ? (
                <div className="text-center py-12">
                  <div className="inline-flex items-center justify-center w-16 h-16 rounded-full bg-success/10 text-success mb-4">
                    <CheckCircle2 className="w-8 h-8" />
                  </div>
                  <h3 className="text-xl font-display font-semibold text-foreground">No Issues Found!</h3>
                  <p className="text-muted-foreground mt-2">The report matches all expected reference values and formats.</p>
                </div>
              ) : (
                result.issues.map((issue, i) => (
                  <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.05 }} key={i}>
                    <IssueCard issue={issue} />
                  </motion.div>
                ))
              )}
            </div>
          )}

          {activeTab === "data" && (
            <div className="space-y-8">
              {/* Substances */}
              <div>
                <h3 className="text-lg font-display font-semibold mb-4 flex items-center gap-2">
                  <Beaker className="w-5 h-5 text-primary" /> Extracted Substances
                </h3>
                {result.extractedData.substances.length > 0 ? (
                  <div className="overflow-x-auto border border-border rounded-xl">
                    <table className="w-full text-sm text-left">
                      <thead className="bg-secondary text-secondary-foreground text-xs uppercase font-semibold">
                        <tr>
                          <th className="px-6 py-4">Name</th>
                          <th className="px-6 py-4">Formula</th>
                          <th className="px-6 py-4">Properties</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {result.extractedData.substances.map((sub, i) => (
                          <tr key={i} className="hover:bg-secondary/20 transition-colors">
                            <td className="px-6 py-4 font-medium">{sub.name}</td>
                            <td className="px-6 py-4 font-mono text-primary">{sub.formula || '-'}</td>
                            <td className="px-6 py-4">
                              {sub.properties && Object.keys(sub.properties).length > 0 ? (
                                <div className="flex flex-wrap gap-2">
                                  {Object.entries(sub.properties).map(([k, v]) => (
                                    <span key={k} className="inline-flex text-xs bg-muted text-muted-foreground px-2 py-1 rounded">
                                      <strong className="mr-1">{k}:</strong> {v}
                                    </span>
                                  ))}
                                </div>
                              ) : '-'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="text-muted-foreground text-sm italic">No substances identified in the text.</p>
                )}
              </div>

              {/* Calculations */}
              <div>
                <h3 className="text-lg font-display font-semibold mb-4 flex items-center gap-2">
                  <Calculator className="w-5 h-5 text-primary" /> Calculations
                </h3>
                {result.extractedData.calculations.length > 0 ? (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    {result.extractedData.calculations.map((calc, i) => (
                      <div key={i} className="p-4 border border-border rounded-xl bg-secondary/10">
                        <code className="text-primary font-mono block mb-2 font-semibold text-lg">{calc.formula}</code>
                        <div className="text-sm font-medium text-foreground bg-white border px-3 py-1.5 rounded-lg inline-block">
                          Result: {calc.result}
                        </div>
                        {calc.context && <p className="text-xs text-muted-foreground mt-2">{calc.context}</p>}
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-muted-foreground text-sm italic">No calculations detected.</p>
                )}
              </div>

              {/* Raw OCR / Extracted Text */}
              {result.extractedData.text && result.extractedData.text.trim().length > 0 && (
                <div>
                  <h3 className="text-lg font-display font-semibold mb-4 flex items-center gap-2">
                    <ScanText className="w-5 h-5 text-violet-600" />
                    <span>Извлечённый текст</span>
                    <span className="text-xs font-normal text-muted-foreground ml-1">(OCR)</span>
                  </h3>
                  <div className="relative rounded-xl border border-violet-200 bg-violet-50/50 overflow-hidden">
                    <div className="absolute top-2 right-2 text-[10px] font-mono text-violet-400 bg-white/80 border border-violet-200 rounded px-2 py-0.5">
                      {result.extractedData.text.trim().length} chars
                    </div>
                    <pre className="p-4 text-sm font-mono text-foreground/80 whitespace-pre-wrap break-words max-h-64 overflow-y-auto">
                      {result.extractedData.text.trim()}
                    </pre>
                  </div>
                </div>
              )}
            </div>
          )}

          {activeTab === "originality" && (
            <div className="max-w-3xl mx-auto space-y-8 py-4">
              <div className="flex flex-col items-center justify-center p-8 border border-border rounded-2xl bg-secondary/5 text-center">
                <div className="relative w-40 h-40 flex items-center justify-center mb-4">
                  <svg className="w-full h-full transform -rotate-90">
                    <circle cx="80" cy="80" r="70" className="stroke-border" strokeWidth="12" fill="none" />
                    <circle 
                      cx="80" cy="80" r="70" 
                      className={cn(
                        "transition-all duration-1000 ease-out",
                        result.originality.score > 0.8 ? "stroke-success" : result.originality.score > 0.5 ? "stroke-warning" : "stroke-destructive"
                      )} 
                      strokeWidth="12" fill="none" 
                      strokeDasharray="439.8" 
                      strokeDashoffset={439.8 - (439.8 * result.originality.score)}
                    />
                  </svg>
                  <div className="absolute inset-0 flex flex-col items-center justify-center">
                    <span className="text-4xl font-display font-bold text-foreground">
                      {Math.round(result.originality.score * 100)}%
                    </span>
                    <span className="text-xs text-muted-foreground font-medium uppercase tracking-wide">Original</span>
                  </div>
                </div>
                
                <h3 className="text-xl font-semibold text-foreground">
                  {result.originality.isOriginal ? "Document appears original" : "Potential plagiarism detected"}
                </h3>
                <p className="text-muted-foreground mt-2 max-w-md">
                  This score indicates how much of the text is unique compared to known templates and previous reports in the database.
                </p>
              </div>

              {result.originality.suspiciousFragments.length > 0 && (
                <div>
                  <h4 className="font-semibold text-foreground mb-3 flex items-center gap-2">
                    <AlertTriangle className="w-4 h-4 text-warning" /> 
                    Suspicious Fragments Found
                  </h4>
                  <div className="space-y-3">
                    {result.originality.suspiciousFragments.map((frag, i) => (
                      <div key={i} className="p-4 bg-warning/10 border border-warning/20 rounded-xl text-sm text-foreground/80 font-serif italic border-l-4 border-l-warning">
                        "{frag}"
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </motion.div>
  );
}
