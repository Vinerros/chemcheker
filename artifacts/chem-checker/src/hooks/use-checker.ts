import { useState, useCallback } from "react";
import { useCheckReport, useCheckReportText } from "@workspace/api-client-react";
import { useToast } from "@/hooks/use-toast";

export type CheckerMode = "file" | "text" | "photo";

export function useChecker() {
  const { toast } = useToast();
  const [mode, setMode] = useState<CheckerMode>("file");
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");

  const checkReportMutation = useCheckReport();
  const checkTextMutation = useCheckReportText();

  const isPending = checkReportMutation.isPending || checkTextMutation.isPending;
  const error = checkReportMutation.error || checkTextMutation.error;
  const result = checkReportMutation.data || checkTextMutation.data;

  const handleReset = useCallback(() => {
    setFile(null);
    setText("");
    checkReportMutation.reset();
    checkTextMutation.reset();
  }, [checkReportMutation, checkTextMutation]);

  const handleSubmit = useCallback(async () => {
    if (mode === "file" || mode === "photo") {
      if (!file) {
        toast({ title: "No file selected", description: "Please select a file to analyze.", variant: "destructive" });
        return;
      }
      try {
        await checkReportMutation.mutateAsync({ data: { file } });
      } catch (err) {
        toast({ title: "Analysis Failed", description: "Could not analyze the document.", variant: "destructive" });
      }
    } else {
      if (!text.trim()) {
        toast({ title: "No text provided", description: "Please enter some text to analyze.", variant: "destructive" });
        return;
      }
      try {
        await checkTextMutation.mutateAsync({ data: { text, filename: "Pasted Text.txt" } });
      } catch (err) {
        toast({ title: "Analysis Failed", description: "Could not analyze the text.", variant: "destructive" });
      }
    }
  }, [mode, file, text, checkReportMutation, checkTextMutation, toast]);

  return {
    mode,
    setMode,
    file,
    setFile,
    text,
    setText,
    isPending,
    error,
    result,
    handleSubmit,
    handleReset
  };
}
