import React, { useState, useRef } from 'react';
import { LibraryDocument, uploadDocument } from '../lib/akita';
import { count, fileSize } from '../lib/format';
import { Upload, Sparkles, CheckCircle2, AlertCircle, FileUp, X, RefreshCw } from 'lucide-react';

interface ManuscriptUploadSectionProps {
  onUploadSuccess?: (doc: LibraryDocument) => void;
}

export const ManuscriptUploadSection: React.FC<ManuscriptUploadSectionProps> = ({
  onUploadSuccess,
}) => {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [overrideTitle, setOverrideTitle] = useState('');
  const [uploading, setUploading] = useState(false);
  const [uploadedDoc, setUploadedDoc] = useState<LibraryDocument | null>(null);
  const [errorMsg, setErrorMsg] = useState('');

  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleFileChange = (file: File | null) => {
    if (!file) return;
    setErrorMsg('');
    setUploadedDoc(null);

    if (!file.name.toLowerCase().endsWith('.pdf')) {
      clearFile();
      setErrorMsg('Please select a PDF document (.pdf).');
      return;
    }
    setSelectedFile(file);
  };

  const clearFile = () => {
    setSelectedFile(null);
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(true);
  };

  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    if (uploading) return;

    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      handleFileChange(e.dataTransfer.files[0]);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedFile) {
      setErrorMsg('Please select a PDF document (.pdf).');
      return;
    }
    setUploading(true);
    setErrorMsg('');
    setUploadedDoc(null);

    try {
      const doc = await uploadDocument(selectedFile, overrideTitle);
      setUploadedDoc(doc);
      clearFile();
      setOverrideTitle('');
      onUploadSuccess?.(doc);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="space-y-6 max-w-4xl mx-auto">
      <div>
        <span className="text-xs font-bold text-indigo-400 tracking-wider uppercase italic block mb-1">
          FACULTY MANUSCRIPT INDEXING
        </span>
        <h2 className="text-2xl sm:text-3xl font-black text-white uppercase italic flex items-center gap-2">
          <Upload className="w-6 h-6 text-indigo-400" /> Upload & Index PDF Research Manuscript
        </h2>
        <p className="text-xs text-slate-400 mt-1 font-medium">
          PDFs are split into passages and embedded locally. About 1 minute per paper on CPU.
        </p>
      </div>

      {uploadedDoc && (
        <div role="status" className="p-4 bg-emerald-500/10 border border-emerald-500/30 rounded-2xl text-emerald-400 text-xs font-bold space-y-3">
          <div className="flex items-center space-x-2">
            <CheckCircle2 className="w-5 h-5 shrink-0 text-emerald-400" />
            <span>Manuscript uploaded and indexed into the library.</span>
          </div>
          <div className="pt-2 border-t border-emerald-500/20 text-slate-200">
            <span className="text-emerald-300 font-extrabold uppercase">Indexed Title:</span> {uploadedDoc.title}{' '}
            <span className="text-slate-400 font-mono">
              ({count(uploadedDoc.pages, 'page')}, {count(uploadedDoc.chunks, 'passage')})
            </span>
          </div>
        </div>
      )}

      <form onSubmit={handleSubmit} className="bg-slate-900 border border-slate-800 rounded-3xl p-6 sm:p-8 space-y-6 shadow-2xl">

        {/* DRAG & DROP ZONE WITH REAL FILE INPUT */}
        <label
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
          className={`block border-2 border-dashed rounded-2xl p-8 text-center cursor-pointer transition-all focus-within:ring-2 focus-within:ring-indigo-500 ${
            isDragging
              ? 'border-indigo-400 bg-indigo-950/40 scale-[1.01]'
              : selectedFile
              ? 'border-emerald-500/60 bg-emerald-950/20'
              : 'border-slate-700 hover:border-indigo-500/50 bg-slate-950/60'
          }`}
        >
          <input
            type="file"
            ref={fileInputRef}
            accept=".pdf,application/pdf"
            disabled={uploading}
            onChange={(e) => {
              if (e.target.files && e.target.files.length > 0) {
                handleFileChange(e.target.files[0]);
              }
            }}
            className="sr-only"
          />

          {selectedFile ? (
            <div className="space-y-2">
              <div className="w-12 h-12 bg-emerald-500/20 text-emerald-400 border border-emerald-500/30 rounded-2xl flex items-center justify-center mx-auto">
                <FileUp className="w-6 h-6" />
              </div>
              <p className="text-sm font-black text-white uppercase italic break-all">
                {selectedFile.name}
              </p>
              <p className="text-xs text-slate-400 font-mono">
                Size: {fileSize(selectedFile.size)} • Ready for upload
              </p>
              <button
                type="button"
                disabled={uploading}
                onClick={(e) => {
                  e.preventDefault();
                  clearFile();
                }}
                className="mt-2 text-xs font-bold text-red-400 hover:text-red-300 flex items-center gap-1 mx-auto disabled:opacity-50"
              >
                <X className="w-3.5 h-3.5" /> Remove selected file
              </button>
            </div>
          ) : (
            <div className="space-y-3">
              <div className="w-12 h-12 bg-indigo-500/10 text-indigo-400 border border-indigo-500/20 rounded-2xl flex items-center justify-center mx-auto">
                <Upload className="w-6 h-6" />
              </div>
              <div>
                <p className="text-sm font-black uppercase tracking-wider text-slate-100">
                  Click to select or Drag & Drop PDF Research Manuscript
                </p>
                <p className="text-xs text-slate-400 mt-1">Supports PDF (.pdf) files up to 100 MB</p>
              </div>
              <span className="inline-block px-4 py-2 bg-indigo-600/20 hover:bg-indigo-600/30 border border-indigo-500/40 text-indigo-300 rounded-xl text-xs font-bold uppercase tracking-wider transition-colors">
                Browse Files
              </span>
            </div>
          )}
        </label>

        {/* Optional Title Override */}
        <div className="p-4 bg-slate-950/60 border border-slate-800 rounded-2xl space-y-3">
          <label htmlFor="upload-title" className="text-xs font-bold uppercase tracking-wider text-slate-400 flex items-center gap-1.5">
            <Sparkles className="w-4 h-4 text-indigo-400" /> Optional Title Override
          </label>
          <input
            id="upload-title"
            type="text"
            value={overrideTitle}
            disabled={uploading}
            onChange={(e) => setOverrideTitle(e.target.value)}
            placeholder="Leave blank to use the title found in the PDF"
            className="w-full p-3 bg-slate-900 border border-slate-800 rounded-xl text-xs font-bold text-slate-200 placeholder-slate-500 focus:ring-2 focus:ring-indigo-500 focus:outline-none"
          />
        </div>

        {/* SUBMIT BUTTON */}
        <div className="space-y-3">
          <button
            type="submit"
            disabled={uploading}
            className="w-full py-4 bg-indigo-600 hover:bg-indigo-500 text-white font-black uppercase tracking-wider rounded-2xl text-xs transition-all shadow-lg shadow-indigo-600/30 flex items-center justify-center space-x-2 disabled:opacity-50 disabled:cursor-wait cursor-pointer"
          >
            {uploading ? (
              <>
                <RefreshCw className="w-4 h-4 animate-spin text-indigo-200" />
                <span>Indexing. About 1 minute per paper on CPU.</span>
              </>
            ) : (
              <>
                <Sparkles className="w-4 h-4 text-indigo-200" />
                <span>Upload & Index Manuscript Now</span>
              </>
            )}
          </button>

          {errorMsg && (
            <div role="alert" className="p-4 bg-red-500/10 border border-red-500/30 rounded-2xl text-red-400 text-xs font-bold flex items-center space-x-2">
              <AlertCircle className="w-5 h-5 shrink-0 text-red-400" />
              <span>{errorMsg}</span>
            </div>
          )}
        </div>

      </form>
    </div>
  );
};
