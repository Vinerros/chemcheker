import { useState } from "react";
import { useGetReferenceSubstances } from "@workspace/api-client-react";
import { Search, Database, AlertCircle, Droplets, ThermometerSun, Weight } from "lucide-react";
import { motion } from "framer-motion";

export default function Reference() {
  const { data: substances, isLoading, error } = useGetReferenceSubstances();
  const [search, setSearch] = useState("");

  const filtered = substances?.filter(sub =>
    (sub.name ?? "").toLowerCase().includes(search.toLowerCase()) ||
    (sub.formula ?? "").toLowerCase().includes(search.toLowerCase())
  ) || [];

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      <div className="mb-8 flex flex-col md:flex-row md:items-end justify-between gap-6">
        <div>
          <h1 className="text-3xl font-display font-bold text-foreground flex items-center gap-3">
            <Database className="w-8 h-8 text-primary" /> Reference Database
          </h1>
          <p className="text-muted-foreground mt-2 max-w-2xl">
            This database is used to cross-reference properties found in uploaded lab reports. All values are standardized at standard temperature and pressure (STP).
          </p>
        </div>

        <div className="relative w-full md:w-96">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-muted-foreground" />
          <input 
            type="text" 
            placeholder="Search by name or formula..." 
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-10 pr-4 py-3 bg-white border border-border rounded-xl focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary transition-all shadow-sm"
          />
        </div>
      </div>

      {isLoading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {[1,2,3,4,5,6].map(i => (
            <div key={i} className="bg-card border border-border/50 rounded-2xl h-48 animate-pulse" />
          ))}
        </div>
      ) : error ? (
        <div className="bg-destructive/10 border border-destructive/20 text-destructive p-6 rounded-2xl flex items-start gap-4">
          <AlertCircle className="w-6 h-6 shrink-0" />
          <div>
            <h3 className="font-semibold text-lg">Failed to load database</h3>
            <p className="opacity-80">Could not connect to the reference API. Please try again later.</p>
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {filtered.length === 0 ? (
            <div className="col-span-full py-12 text-center text-muted-foreground border-2 border-dashed border-border rounded-2xl">
              No substances found matching "{search}"
            </div>
          ) : (
            filtered.map((sub, i) => (
              <motion.div 
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: i * 0.05 }}
                key={sub.formula} 
                className="bg-card rounded-2xl border border-border/60 p-6 shadow-lg shadow-black/5 hover:shadow-xl hover:border-primary/30 transition-all group relative overflow-hidden"
              >
                <div className="absolute top-0 right-0 p-4 opacity-5 group-hover:opacity-10 transition-opacity">
                  <span className="font-display font-bold text-6xl text-primary">{sub.formula.replace(/[^A-Za-z]/g, '')[0]}</span>
                </div>
                
                <div className="flex justify-between items-start mb-4">
                  <div>
                    <h3 className="text-xl font-bold text-foreground">{sub.name}</h3>
                    <code className="text-sm font-semibold text-primary px-2 py-1 bg-primary/10 rounded-md inline-block mt-2">
                      {sub.formula}
                    </code>
                  </div>
                </div>

                <div className="space-y-3 mt-6">
                  <div className="flex items-center gap-3 text-sm">
                    <Weight className="w-4 h-4 text-muted-foreground" />
                    <span className="text-muted-foreground w-24">Molar Mass</span>
                    <span className="font-medium text-foreground">{sub.molarMass} g/mol</span>
                  </div>
                  
                  {sub.meltingPoint !== null && (
                    <div className="flex items-center gap-3 text-sm">
                      <ThermometerSun className="w-4 h-4 text-muted-foreground" />
                      <span className="text-muted-foreground w-24">Melting Pt.</span>
                      <span className="font-medium text-foreground">{sub.meltingPoint} °C</span>
                    </div>
                  )}
                  
                  {sub.boilingPoint !== null && (
                    <div className="flex items-center gap-3 text-sm">
                      <ThermometerSun className="w-4 h-4 text-destructive/70" />
                      <span className="text-muted-foreground w-24">Boiling Pt.</span>
                      <span className="font-medium text-foreground">{sub.boilingPoint} °C</span>
                    </div>
                  )}
                  
                  {sub.solubility && (
                    <div className="flex items-start gap-3 text-sm">
                      <Droplets className="w-4 h-4 text-primary/70 shrink-0 mt-0.5" />
                      <span className="text-muted-foreground w-24 shrink-0">Solubility</span>
                      <span className="font-medium text-foreground">{sub.solubility}</span>
                    </div>
                  )}
                </div>
              </motion.div>
            ))
          )}
        </div>
      )}
    </div>
  );
}
