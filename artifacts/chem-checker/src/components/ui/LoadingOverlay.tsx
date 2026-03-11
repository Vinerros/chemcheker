import { motion } from "framer-motion";
import { Beaker, Search, RefreshCw } from "lucide-react";

export function LoadingOverlay({ message = "Analyzing report..." }: { message?: string }) {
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
          className="absolute inset-0 rounded-full border-t-2 border-primary/30 w-16 h-16 -ml-2 -mt-2"
        />
        <div className="bg-primary/10 text-primary p-4 rounded-full">
          <Beaker className="w-8 h-8 animate-pulse" />
        </div>
      </div>
      <h3 className="mt-6 text-lg font-display font-semibold text-foreground">{message}</h3>
      <div className="flex items-center gap-2 mt-2 text-sm text-muted-foreground">
        <RefreshCw className="w-3 h-3 animate-spin" />
        <span>Cross-referencing database</span>
      </div>
    </motion.div>
  );
}
