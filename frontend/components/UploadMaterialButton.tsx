/**
 * components/UploadMaterialButton.tsx — Dynamic Study Material Ingestion Component
 * 
 * "use client" because it handles state for modal dialog, upload forms, drag-and-drop,
 * and calls the backend API client.
 */
"use client";

import { useState, useRef } from "react";
import { useRouter } from "next/navigation";
import { uploadChapter } from "@/lib/api";

interface UploadMaterialButtonProps {
  token: string;
}

type MaterialType = "pdf" | "slide" | "audio";

const TYPE_CONFIG = {
  pdf: {
    label: "Raw PDF",
    accept: ".pdf",
    description: "Upload textbook chapters, articles, or notes (PDF format)",
    color: "from-rose-500 to-red-600",
    bgHover: "hover:bg-rose-50/40",
  },
  slide: {
    label: "Slide Deck",
    accept: ".ppt,.pptx,.pdf",
    description: "Upload university slide decks or presentations (PPTX/PDF)",
    color: "from-amber-500 to-orange-600",
    bgHover: "hover:bg-amber-50/40",
  },
  audio: {
    label: "Audio Lecture",
    accept: ".mp3,.wav,.m4a,.mpeg",
    description: "Upload recorded lectures or audio guides (MP3/WAV/M4A)",
    color: "from-violet-500 to-indigo-600",
    bgHover: "hover:bg-violet-50/40",
  },
};

export default function UploadMaterialButton({ token }: UploadMaterialButtonProps) {
  const router = useRouter();
  const [isOpen, setIsOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [selectedType, setSelectedType] = useState<MaterialType | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [isDragOver, setIsDragOver] = useState(false);
  
  // Ingestion states
  const [status, setStatus] = useState<"idle" | "uploading" | "success" | "error">("idle");
  const [loadingMessage, setLoadingMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Simulated progress messages for dynamic feel
  const startLoadingSimulation = () => {
    const messages = [
      "Uploading document to DentalQuest API...",
      "Activating Gemini Multimodal AI...",
      "Analyzing document flow and extracting concepts...",
      "Cross-referencing terminology & generating definitions...",
      "Formulating medical & clinical correlations...",
      "Synthesizing Knowledge Graph topology...",
      "Building neural FAISS index & embeddings...",
      "Seeding database tables..."
    ];
    
    let index = 0;
    setLoadingMessage(messages[0]);
    
    const interval = setInterval(() => {
      index++;
      if (index < messages.length) {
        setLoadingMessage(messages[index]);
      } else {
        clearInterval(interval);
      }
    }, 2800);
    
    return interval;
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      setFile(e.target.files[0]);
      if (!title) {
        // Auto-generate title from filename
        const cleanName = e.target.files[0].name
          .replace(/\.[^/.]+$/, "") // remove extension
          .replace(/[_-]/g, " ") // replace dashes/underscores with space
          .trim();
        setTitle(cleanName.charAt(0).toUpperCase() + cleanName.slice(1));
      }
    }
  };

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragOver(true);
  };

  const handleDragLeave = () => {
    setIsDragOver(false);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragOver(false);
    
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      const droppedFile = e.dataTransfer.files[0];
      setFile(droppedFile);
      if (!title) {
        const cleanName = droppedFile.name
          .replace(/\.[^/.]+$/, "")
          .replace(/[_-]/g, " ")
          .trim();
        setTitle(cleanName.charAt(0).toUpperCase() + cleanName.slice(1));
      }
    }
  };

  const resetForm = () => {
    setTitle("");
    setSelectedType(null);
    setFile(null);
    setStatus("idle");
    setErrorMessage("");
    setLoadingMessage("");
  };

  const handleOpen = () => {
    resetForm();
    setIsOpen(true);
  };

  const handleClose = () => {
    if (status === "uploading") return; // Prevent closing while processing
    setIsOpen(false);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !file || !selectedType) return;

    setStatus("uploading");
    setErrorMessage("");
    const progressInterval = startLoadingSimulation();

    try {
      await uploadChapter(title, file, token);
      clearInterval(progressInterval);
      setStatus("success");
      
      // Auto refresh the layout and dashboard to show the new chapter
      router.refresh();
      
      setTimeout(() => {
        setIsOpen(false);
        resetForm();
      }, 2000);
    } catch (err: any) {
      clearInterval(progressInterval);
      setStatus("error");
      setErrorMessage(err.message || "Failed to process your study material. Please verify your Supabase project status.");
    }
  };

  return (
    <>
      {/* Upload Trigger Button */}
      <button
        onClick={handleOpen}
        className="flex items-center gap-2 bg-gradient-to-r from-teal-600 to-cyan-600 hover:from-teal-700 hover:to-cyan-700 text-white font-semibold px-5 py-2.5 rounded-xl shadow-md shadow-teal-600/10 hover:shadow-teal-700/20 active:scale-95 transition-all duration-200"
      >
        <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 4v16m8-8H4" />
        </svg>
        <span>Upload Material</span>
      </button>

      {/* Ingestion Modal Backdrop */}
      {isOpen && (
        <div className="fixed inset-0 z-50 overflow-y-auto flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm animate-fade-in">
          {/* Modal Card */}
          <div className="bg-white w-full max-w-xl rounded-2xl shadow-xl border border-slate-200 overflow-hidden relative flex flex-col max-h-[90vh]">
            
            {/* Header */}
            <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
              <div>
                <h3 className="text-lg font-bold text-slate-900">Ingest Study Material</h3>
                <p className="text-xs text-slate-400">Add dynamic study materials for adaptive quiz generation</p>
              </div>
              <button
                onClick={handleClose}
                disabled={status === "uploading"}
                className="text-slate-400 hover:text-slate-600 transition disabled:opacity-30"
              >
                <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                </svg>
              </button>
            </div>

            {/* Ingestion Status Overlay */}
            {status === "uploading" && (
              <div className="flex-1 p-8 flex flex-col items-center justify-center text-center bg-white">
                <div className="relative w-20 h-20 mb-6 flex items-center justify-center">
                  <div className="absolute inset-0 border-4 border-teal-100 rounded-full"></div>
                  <div className="absolute inset-0 border-4 border-teal-600 border-t-transparent rounded-full animate-spin"></div>
                  <svg className="w-8 h-8 text-teal-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
                  </svg>
                </div>
                <h4 className="text-lg font-bold text-slate-900 mb-2">Analyzing Material</h4>
                <p className="text-sm text-slate-500 max-w-sm leading-relaxed mb-4">
                  {loadingMessage}
                </p>
                <div className="w-full max-w-xs bg-slate-100 h-1.5 rounded-full overflow-hidden">
                  <div className="bg-teal-600 h-full w-[70%] animate-pulse rounded-full"></div>
                </div>
                <p className="text-xs text-slate-400 mt-6">This can take up to 20 seconds. Please do not close this window.</p>
              </div>
            )}

            {/* Success State Overlay */}
            {status === "success" && (
              <div className="flex-1 p-8 flex flex-col items-center justify-center text-center bg-white animate-scale-in">
                <div className="w-16 h-16 bg-green-50 rounded-full flex items-center justify-center border border-green-200 mb-6">
                  <svg className="w-8 h-8 text-green-600 animate-bounce" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M5 13l4 4L19 7" />
                  </svg>
                </div>
                <h4 className="text-xl font-bold text-slate-900 mb-1">Ingestion Complete!</h4>
                <p className="text-sm text-green-600 font-medium mb-3">Chapter successfully processed by Gemini AI</p>
                <p className="text-sm text-slate-500 max-w-xs">
                  Your customized material and Knowledge Graph are seeded. You can start practicing immediately!
                </p>
              </div>
            )}

            {/* Form Mode */}
            {(status === "idle" || status === "error") && (
              <form onSubmit={handleSubmit} className="flex-1 overflow-y-auto p-6 flex flex-col gap-6">
                
                {/* Error Banner */}
                {status === "error" && (
                  <div className="bg-red-50 border border-red-200 text-red-700 text-sm px-4 py-3 rounded-xl flex items-start gap-3">
                    <svg className="w-5 h-5 text-red-500 shrink-0 mt-0.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
                    </svg>
                    <div className="flex-1">
                      <p className="font-semibold">Failed to process file</p>
                      <p className="text-xs text-red-600 mt-1">{errorMessage}</p>
                    </div>
                  </div>
                )}

                {/* Step 1: Material Type Selector */}
                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-3">
                    1. Select Study Material Type
                  </label>
                  <div className="grid grid-cols-3 gap-3">
                    {(Object.keys(TYPE_CONFIG) as MaterialType[]).map((type) => {
                      const cfg = TYPE_CONFIG[type];
                      const isSelected = selectedType === type;
                      return (
                        <button
                          key={type}
                          type="button"
                          onClick={() => {
                            setSelectedType(type);
                            setFile(null); // Reset file on type switch
                          }}
                          className={`flex flex-col items-center justify-center p-4 rounded-xl border text-center transition-all duration-200 ${
                            isSelected
                              ? "bg-teal-50 border-teal-500 shadow-sm shadow-teal-500/5 ring-1 ring-teal-500"
                              : "bg-white border-slate-200 hover:border-slate-300 hover:bg-slate-50/50"
                          }`}
                        >
                          {/* Rich SVG Icons */}
                          {type === "pdf" && (
                            <svg className={`w-8 h-8 mb-2 ${isSelected ? 'text-rose-600' : 'text-slate-400'}`} fill="none" stroke="currentColor" viewBox="0 0 24 24">
                              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.5" d="M7 21h10a2 2 0 002-2V9.414a1 1 0 00-.293-.707l-5.414-5.414A1 1 0 0012.586 3H7a2 2 0 00-2 2v14a2 2 0 002 2z" />
                              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.5" d="M9 9h1.5M9 13h5m-5 4h5" />
                            </svg>
                          )}
                          {type === "slide" && (
                            <svg className={`w-8 h-8 mb-2 ${isSelected ? 'text-amber-600' : 'text-slate-400'}`} fill="none" stroke="currentColor" viewBox="0 0 24 24">
                              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.5" d="M7 12l3-3 3 3 4-4M8 21h8M12 17v4M3 4h18M4 4v10a2 2 0 002 2h12a2 2 0 002-2V4" />
                            </svg>
                          )}
                          {type === "audio" && (
                            <svg className={`w-8 h-8 mb-2 ${isSelected ? 'text-violet-600' : 'text-slate-400'}`} fill="none" stroke="currentColor" viewBox="0 0 24 24">
                              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.5" d="M19 11a7 7 0 01-7 7m0 0a7 7 0 01-7-7m7 7v4m0 0H8m4 0h4m-4-8a3 3 0 01-3-3V5a3 3 0 116 0v6a3 3 0 01-3 3z" />
                            </svg>
                          )}
                          <span className={`text-xs font-bold ${isSelected ? 'text-teal-900' : 'text-slate-600'}`}>
                            {cfg.label}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {selectedType && (
                  <>
                    {/* Step 2: Title input */}
                    <div>
                      <label htmlFor="title-input" className="block text-sm font-semibold text-slate-700 mb-1.5">
                        2. Material Title / Chapter Name
                      </label>
                      <input
                        id="title-input"
                        type="text"
                        required
                        value={title}
                        onChange={(e) => setTitle(e.target.value)}
                        placeholder="e.g. Cone Beam Artifacts, Digital Sensor Physics"
                        className="w-full border border-slate-200 bg-slate-50 focus:bg-white rounded-xl px-4 py-2.5 text-sm text-slate-800 focus:outline-none focus:ring-2 focus:ring-teal-500/20 focus:border-teal-500 transition-all"
                      />
                    </div>

                    {/* Step 3: Drag & drop file area */}
                    <div>
                      <label className="block text-sm font-semibold text-slate-700 mb-1.5">
                        3. File Upload
                      </label>
                      <input
                        type="file"
                        ref={fileInputRef}
                        onChange={handleFileChange}
                        accept={TYPE_CONFIG[selectedType].accept}
                        className="hidden"
                      />
                      
                      <div
                        onDragOver={handleDragOver}
                        onDragLeave={handleDragLeave}
                        onDrop={handleDrop}
                        onClick={() => fileInputRef.current?.click()}
                        className={`w-full py-8 px-6 border-2 border-dashed rounded-2xl flex flex-col items-center justify-center text-center cursor-pointer transition-all duration-200 ${
                          isDragOver
                            ? "border-teal-500 bg-teal-50/50 scale-[0.99]"
                            : file
                            ? "border-emerald-500/50 bg-emerald-50/10 hover:bg-emerald-50/20"
                            : "border-slate-200 hover:border-slate-300 hover:bg-slate-50/40"
                        }`}
                      >
                        {file ? (
                          <>
                            {/* File selected icon */}
                            <div className="w-12 h-12 rounded-xl bg-emerald-50 flex items-center justify-center border border-emerald-100 mb-3 animate-scale-in">
                              <svg className="w-6 h-6 text-emerald-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                              </svg>
                            </div>
                            <span className="text-sm font-bold text-slate-900 truncate max-w-xs mb-1">
                              {file.name}
                            </span>
                            <span className="text-xs text-slate-400">
                              {(file.size / 1024 / 1024).toFixed(2)} MB • Click to change
                            </span>
                          </>
                        ) : (
                          <>
                            {/* Upload Cloud icon */}
                            <div className="w-12 h-12 rounded-xl bg-slate-50 flex items-center justify-center border border-slate-100 mb-3 text-slate-400">
                              <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
                              </svg>
                            </div>
                            <span className="text-sm font-bold text-slate-700 mb-1">
                              Click or Drag file here
                            </span>
                            <span className="text-xs text-slate-400 max-w-xs leading-normal">
                              Supports {TYPE_CONFIG[selectedType].label} files ({TYPE_CONFIG[selectedType].accept.replace(/,/g, ", ")}) up to 25MB
                            </span>
                          </>
                        )}
                      </div>
                    </div>
                  </>
                )}

                {/* Footer Buttons */}
                <div className="flex items-center gap-3 border-t border-slate-100 pt-5 mt-auto">
                  <button
                    type="button"
                    onClick={handleClose}
                    className="flex-1 bg-slate-50 hover:bg-slate-100 text-slate-700 font-semibold px-4 py-2.5 rounded-xl border border-slate-200 transition-all text-sm"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={!title.trim() || !file || !selectedType}
                    className="flex-grow bg-gradient-to-r from-teal-600 to-cyan-600 hover:from-teal-700 hover:to-cyan-700 text-white font-semibold px-4 py-2.5 rounded-xl shadow-sm disabled:opacity-30 disabled:pointer-events-none hover:shadow-md hover:shadow-teal-500/10 transition-all active:scale-[0.99] text-sm"
                  >
                    Process & Ingest
                  </button>
                </div>
              </form>
            )}

          </div>
        </div>
      )}
    </>
  );
}
