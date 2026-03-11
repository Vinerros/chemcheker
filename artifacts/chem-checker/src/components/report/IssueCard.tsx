import { type CheckIssue } from "@workspace/api-client-react";
import { AlertCircle, CheckCircle2, Info, XCircle } from "lucide-react";
import { cn } from "@/lib/utils";

export function IssueCard({ issue }: { issue: CheckIssue }) {
  const config = {
    error: {
      icon: XCircle,
      colors: "bg-destructive/5 border-destructive/20 text-destructive",
      iconColor: "text-destructive",
      badge: "bg-destructive text-destructive-foreground",
    },
    warning: {
      icon: AlertCircle,
      colors: "bg-warning/5 border-warning/20 text-warning-foreground",
      iconColor: "text-warning",
      badge: "bg-warning text-warning-foreground",
    },
    ok: {
      icon: CheckCircle2,
      colors: "bg-success/5 border-success/20 text-success-foreground",
      iconColor: "text-success",
      badge: "bg-success text-success-foreground",
    }
  }[issue.severity];

  const Icon = config.icon;

  return (
    <div className={cn(
      "relative overflow-hidden rounded-xl border p-4 sm:p-5 transition-all duration-200 hover:shadow-md",
      config.colors,
      "bg-card text-foreground" // Override bg to keep it white, use border for color
    )}>
      {/* Left color accent bar */}
      <div className={cn("absolute left-0 top-0 bottom-0 w-1.5", config.badge)} />
      
      <div className="flex gap-4">
        <div className={cn("mt-0.5", config.iconColor)}>
          <Icon className="w-5 h-5" />
        </div>
        
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 mb-1">
            <span className={cn("text-[10px] uppercase tracking-wider font-bold px-2 py-0.5 rounded-full", config.badge)}>
              {issue.category.replace('_', ' ')}
            </span>
            {issue.severity !== 'ok' && (
              <span className={cn("text-xs font-medium uppercase tracking-wider", config.iconColor)}>
                {issue.severity}
              </span>
            )}
          </div>
          
          <p className="font-medium text-foreground mb-2">{issue.message}</p>
          
          {issue.detail && (
            <p className="text-sm text-muted-foreground mb-3">{issue.detail}</p>
          )}
          
          {(issue.expected || issue.found) && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mt-3">
              {issue.expected && (
                <div className="bg-success/10 border border-success/20 rounded-lg p-2.5">
                  <div className="text-[10px] font-bold text-success uppercase tracking-wider mb-1">Expected</div>
                  <code className="text-sm text-foreground font-mono break-all">{issue.expected}</code>
                </div>
              )}
              {issue.found && (
                <div className="bg-destructive/10 border border-destructive/20 rounded-lg p-2.5">
                  <div className="text-[10px] font-bold text-destructive uppercase tracking-wider mb-1">Found</div>
                  <code className="text-sm text-foreground font-mono break-all">{issue.found}</code>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
